"""Account-scoped reconciliation of broker orders/deals/positions to intents.

The engine is deterministic and read-only. It never infers broker rejection
from missing data and never mutates an execution intent.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum

from trader_eye_domain.history import DealSnapshot, HistoricalOrderSnapshot
from trader_eye_domain.models import AccountSnapshot, OrderSnapshot, PositionSnapshot

from .execution_state import ExecutionIntent, ExecutionState


class BrokerReconciliationStatus(StrEnum):
    CONSISTENT = "CONSISTENT"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    SAFE_HOLD = "SAFE_HOLD"


class BrokerReconciliationSeverity(StrEnum):
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class BrokerReconciliationCode(StrEnum):
    BROKER_HISTORY_INCOMPLETE = "BROKER_HISTORY_INCOMPLETE"
    BROKER_POSITIONS_INCOMPLETE = "BROKER_POSITIONS_INCOMPLETE"
    DUPLICATE_BROKER_POSITION_TICKET = "DUPLICATE_BROKER_POSITION_TICKET"
    DUPLICATE_BROKER_ORDER_TICKET = "DUPLICATE_BROKER_ORDER_TICKET"
    DUPLICATE_BROKER_DEAL_TICKET = "DUPLICATE_BROKER_DEAL_TICKET"
    DUPLICATE_INTENT_ORDER_ID = "DUPLICATE_INTENT_ORDER_ID"
    INTENT_SUBMISSION_UNRESOLVED = "INTENT_SUBMISSION_UNRESOLVED"
    INTENT_BROKER_EVIDENCE_MISSING = "INTENT_BROKER_EVIDENCE_MISSING"
    INTENT_BROKER_EVIDENCE_UNVERIFIED = "INTENT_BROKER_EVIDENCE_UNVERIFIED"
    INTENT_EVIDENCE_FOUND_NEEDS_STATE_ADVANCE = "INTENT_EVIDENCE_FOUND_NEEDS_STATE_ADVANCE"
    REJECTED_INTENT_HAS_BROKER_EVIDENCE = "REJECTED_INTENT_HAS_BROKER_EVIDENCE"
    UNMATCHED_BROKER_ORDER = "UNMATCHED_BROKER_ORDER"
    UNMATCHED_BROKER_DEAL = "UNMATCHED_BROKER_DEAL"
    TRADE_DEAL_WITHOUT_ORDER_LINK = "TRADE_DEAL_WITHOUT_ORDER_LINK"
    UNKNOWN_BROKER_DEAL_TYPE = "UNKNOWN_BROKER_DEAL_TYPE"
    POSITION_IDENTIFIER_UNAVAILABLE = "POSITION_IDENTIFIER_UNAVAILABLE"
    POSITION_WITHOUT_DEAL_LINK = "POSITION_WITHOUT_DEAL_LINK"
    POSITION_LINK_UNVERIFIED_HISTORY_INCOMPLETE = "POSITION_LINK_UNVERIFIED_HISTORY_INCOMPLETE"
    POSITION_FROM_UNMATCHED_DEAL = "POSITION_FROM_UNMATCHED_DEAL"
    POSITION_DEAL_SYMBOL_MISMATCH = "POSITION_DEAL_SYMBOL_MISMATCH"
    POSITION_OPENING_DEAL_LINK_MISSING = "POSITION_OPENING_DEAL_LINK_MISSING"


@dataclass(frozen=True, slots=True)
class BrokerReconciliationIssue:
    code: BrokerReconciliationCode
    severity: BrokerReconciliationSeverity
    entity_type: str
    entity_id: str
    detail: str


@dataclass(frozen=True, slots=True)
class BrokerReconciliationReport:
    status: BrokerReconciliationStatus
    account_login: int
    broker_server: str
    positions_seen: int
    active_orders_seen: int
    historical_orders_seen: int
    deals_seen: int
    intents_seen: int
    matched_intent_keys: tuple[str, ...]
    issues: tuple[BrokerReconciliationIssue, ...]
    reconciled_at_utc: datetime

    @property
    def is_consistent(self) -> bool:
        return self.status is BrokerReconciliationStatus.CONSISTENT


def _require_utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


def _duplicate_values(values: list[str]) -> set[str]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for value in values:
        if value in seen:
            duplicates.add(value)
        seen.add(value)
    return duplicates


def reconcile_broker_state(
    *,
    account: AccountSnapshot,
    positions: tuple[PositionSnapshot, ...],
    active_orders: tuple[OrderSnapshot, ...],
    historical_orders: tuple[HistoricalOrderSnapshot, ...],
    deals: tuple[DealSnapshot, ...],
    intents: tuple[ExecutionIntent, ...],
    history_complete: bool,
    positions_complete: bool,
    now_utc: datetime | None = None,
) -> BrokerReconciliationReport:
    """Cross-check broker evidence and local intents; never auto-advance state."""
    now = now_utc or datetime.now(timezone.utc)
    _require_utc(now, "now_utc")
    _require_utc(account.captured_at_utc, "account.captured_at_utc")
    issues: list[BrokerReconciliationIssue] = []

    def issue(
        code: BrokerReconciliationCode,
        severity: BrokerReconciliationSeverity,
        entity_type: str,
        entity_id: str,
        detail: str,
    ) -> None:
        issues.append(BrokerReconciliationIssue(code, severity, entity_type, entity_id, detail))

    if not history_complete:
        issue(
            BrokerReconciliationCode.BROKER_HISTORY_INCOMPLETE,
            BrokerReconciliationSeverity.CRITICAL,
            "ACCOUNT", str(account.login),
            "Broker history coverage has not been independently verified.",
        )
    if not positions_complete:
        issue(
            BrokerReconciliationCode.BROKER_POSITIONS_INCOMPLETE,
            BrokerReconciliationSeverity.CRITICAL,
            "ACCOUNT", str(account.login),
            "The open-position snapshot is incomplete.",
        )

    position_ids = [str(item.ticket) for item in positions]
    for ticket in sorted(_duplicate_values(position_ids)):
        issue(
            BrokerReconciliationCode.DUPLICATE_BROKER_POSITION_TICKET,
            BrokerReconciliationSeverity.CRITICAL, "POSITION", ticket,
            "The same position ticket appeared more than once in one broker snapshot.",
        )

    active_order_ids = [str(item.ticket) for item in active_orders]
    history_order_ids = [str(item.ticket) for item in historical_orders]
    all_order_ids = active_order_ids + history_order_ids
    for ticket in sorted(_duplicate_values(all_order_ids)):
        issue(
            BrokerReconciliationCode.DUPLICATE_BROKER_ORDER_TICKET,
            BrokerReconciliationSeverity.CRITICAL, "ORDER", ticket,
            "The same order ticket appeared more than once across active/history evidence.",
        )

    deal_ids = [str(item.ticket) for item in deals]
    for ticket in sorted(_duplicate_values(deal_ids)):
        issue(
            BrokerReconciliationCode.DUPLICATE_BROKER_DEAL_TICKET,
            BrokerReconciliationSeverity.CRITICAL, "DEAL", ticket,
            "The same deal ticket appeared more than once in the supplied history.",
        )

    intents_by_order: dict[str, ExecutionIntent] = {}
    intent_order_values: list[str] = []
    for intent in intents:
        if intent.broker_order_id:
            registered_order_id = str(intent.broker_order_id)
            intent_order_values.append(registered_order_id)
            if registered_order_id not in intents_by_order:
                intents_by_order[registered_order_id] = intent
    for duplicate_order_id in sorted(_duplicate_values(intent_order_values)):
        issue(
            BrokerReconciliationCode.DUPLICATE_INTENT_ORDER_ID,
            BrokerReconciliationSeverity.CRITICAL, "INTENT", duplicate_order_id,
            "Multiple local intents claim the same broker order ticket.",
        )

    broker_order_evidence = set(all_order_ids)
    broker_order_evidence.update(
        str(deal.order_ticket) for deal in deals
        if deal.order_ticket is not None and deal.order_ticket > 0
    )
    matched_keys: set[str] = set()
    active_states = {
        ExecutionState.SUBMISSION_SENT,
        ExecutionState.ACKNOWLEDGED,
        ExecutionState.SUBMISSION_UNKNOWN,
        ExecutionState.BROKER_STATE_VERIFIED,
        ExecutionState.POSITION_OPEN,
    }
    for intent in intents:
        intent_order_id = str(intent.broker_order_id) if intent.broker_order_id else None
        if intent.state is ExecutionState.PREPARED:
            if intent_order_id is not None:
                issue(
                    BrokerReconciliationCode.INTENT_SUBMISSION_UNRESOLVED,
                    BrokerReconciliationSeverity.CRITICAL, "INTENT", intent.idempotency_key,
                    "A PREPARED intent unexpectedly contains a broker order ticket.",
                )
            continue
        if intent.state is ExecutionState.REJECTED_BY_BROKER:
            if intent_order_id is not None and intent_order_id in broker_order_evidence:
                issue(
                    BrokerReconciliationCode.REJECTED_INTENT_HAS_BROKER_EVIDENCE,
                    BrokerReconciliationSeverity.CRITICAL, "INTENT", intent.idempotency_key,
                    "Intent is marked rejected but matching broker evidence exists.",
                )
            continue
        if intent.state is ExecutionState.SAFE_HOLD:
            issue(
                BrokerReconciliationCode.INTENT_SUBMISSION_UNRESOLVED,
                BrokerReconciliationSeverity.CRITICAL, "INTENT", intent.idempotency_key,
                "Intent is already in SAFE_HOLD and requires operator resolution.",
            )
            continue
        if intent.state in active_states and intent_order_id is None:
            issue(
                BrokerReconciliationCode.INTENT_SUBMISSION_UNRESOLVED,
                BrokerReconciliationSeverity.CRITICAL, "INTENT", intent.idempotency_key,
                f"{intent.state.value} has no broker order ticket; absence of evidence is not rejection.",
            )
            continue
        if intent_order_id is not None and intent_order_id in broker_order_evidence:
            matched_keys.add(intent.idempotency_key)
            if intent.state in {
                ExecutionState.SUBMISSION_SENT,
                ExecutionState.ACKNOWLEDGED,
                ExecutionState.SUBMISSION_UNKNOWN,
            }:
                issue(
                    BrokerReconciliationCode.INTENT_EVIDENCE_FOUND_NEEDS_STATE_ADVANCE,
                    BrokerReconciliationSeverity.CRITICAL, "INTENT", intent.idempotency_key,
                    "Broker evidence exists; the local state machine needs a guarded evidence-backed transition.",
                )
        elif intent_order_id is not None:
            code = (
                BrokerReconciliationCode.INTENT_BROKER_EVIDENCE_MISSING
                if history_complete
                else BrokerReconciliationCode.INTENT_BROKER_EVIDENCE_UNVERIFIED
            )
            severity = (
                BrokerReconciliationSeverity.CRITICAL
                if history_complete
                else BrokerReconciliationSeverity.WARNING
            )
            issue(
                code, severity, "INTENT", intent.idempotency_key,
                "Matching broker order/deal evidence was not found in the supplied evidence window.",
            )

    for ticket in sorted(set(all_order_ids)):
        if ticket not in intents_by_order:
            issue(
                BrokerReconciliationCode.UNMATCHED_BROKER_ORDER,
                BrokerReconciliationSeverity.CRITICAL, "ORDER", ticket,
                "Broker order has no matching local execution intent; it may be manual or external.",
            )

    cashflow_types = {"2", "3", "5", "6"}
    nontrading_cost_types = {"4", "7", "8", "9", "10", "11", "12"}
    trading_types = {"0", "1"}
    for deal in deals:
        if deal.deal_type in cashflow_types or deal.deal_type in nontrading_cost_types:
            continue
        deal_order_id = (
            str(deal.order_ticket)
            if deal.order_ticket is not None and deal.order_ticket > 0 else None
        )
        if deal.deal_type not in trading_types:
            issue(
                BrokerReconciliationCode.UNKNOWN_BROKER_DEAL_TYPE,
                BrokerReconciliationSeverity.CRITICAL, "DEAL", str(deal.ticket),
                f"Unclassified MT5 deal type {deal.deal_type!r} cannot be safely reconciled.",
            )
        elif deal_order_id is None:
            issue(
                BrokerReconciliationCode.TRADE_DEAL_WITHOUT_ORDER_LINK,
                BrokerReconciliationSeverity.CRITICAL, "DEAL", str(deal.ticket),
                "Trading deal has no valid originating order ticket.",
            )
        elif deal_order_id not in intents_by_order:
            issue(
                BrokerReconciliationCode.UNMATCHED_BROKER_DEAL,
                BrokerReconciliationSeverity.CRITICAL, "DEAL", str(deal.ticket),
                "Trading deal has no matching local execution intent; it may be manual or external.",
            )

    deals_by_position: dict[int, list[DealSnapshot]] = {}
    for deal in deals:
        if (
            deal.deal_type in trading_types
            and deal.position_id is not None
            and deal.position_id > 0
        ):
            deals_by_position.setdefault(deal.position_id, []).append(deal)
    for position in positions:
        if position.position_identifier is None:
            issue(
                BrokerReconciliationCode.POSITION_IDENTIFIER_UNAVAILABLE,
                BrokerReconciliationSeverity.CRITICAL, "POSITION", str(position.ticket),
                "MT5 position identifier is unavailable; ticket is not assumed to equal position_id.",
            )
            continue
        linked_deals = deals_by_position.get(position.position_identifier, [])
        if not linked_deals:
            code = (
                BrokerReconciliationCode.POSITION_WITHOUT_DEAL_LINK
                if history_complete
                else BrokerReconciliationCode.POSITION_LINK_UNVERIFIED_HISTORY_INCOMPLETE
            )
            severity = (
                BrokerReconciliationSeverity.CRITICAL
                if history_complete
                else BrokerReconciliationSeverity.WARNING
            )
            issue(
                code, severity, "POSITION", str(position.ticket),
                "No opening/closing broker deal link was found for this open position.",
            )
            continue
        if any(deal.symbol != position.symbol for deal in linked_deals):
            issue(
                BrokerReconciliationCode.POSITION_DEAL_SYMBOL_MISMATCH,
                BrokerReconciliationSeverity.CRITICAL, "POSITION", str(position.ticket),
                "A deal linked by MT5 position identifier has a different symbol from the open position.",
            )
            continue
        # MT5 DEAL_ENTRY_IN (0) and DEAL_ENTRY_INOUT (2) can establish the
        # currently open exposure. A closing-only deal must not prove who
        # opened the still-open position.
        opening_deals = [
            deal for deal in linked_deals if deal.entry_type in {"0", "2"}
        ]
        if not opening_deals:
            issue(
                BrokerReconciliationCode.POSITION_OPENING_DEAL_LINK_MISSING,
                BrokerReconciliationSeverity.CRITICAL, "POSITION", str(position.ticket),
                "Position has linked history, but no opening/in-out deal proves its origin.",
            )
            continue
        if not any(
            deal.order_ticket is not None
            and deal.order_ticket > 0
            and str(deal.order_ticket) in intents_by_order
            for deal in opening_deals
        ):
            issue(
                BrokerReconciliationCode.POSITION_FROM_UNMATCHED_DEAL,
                BrokerReconciliationSeverity.CRITICAL, "POSITION", str(position.ticket),
                "The opening/in-out deal for this position does not map to a local execution intent.",
            )

    if any(item.severity is BrokerReconciliationSeverity.CRITICAL for item in issues):
        status = BrokerReconciliationStatus.SAFE_HOLD
    elif issues:
        status = BrokerReconciliationStatus.REVIEW_REQUIRED
    else:
        status = BrokerReconciliationStatus.CONSISTENT
    return BrokerReconciliationReport(
        status=status,
        account_login=account.login,
        broker_server=account.server,
        positions_seen=len(positions),
        active_orders_seen=len(active_orders),
        historical_orders_seen=len(historical_orders),
        deals_seen=len(deals),
        intents_seen=len(intents),
        matched_intent_keys=tuple(sorted(matched_keys)),
        issues=tuple(issues),
        reconciled_at_utc=now,
    )
