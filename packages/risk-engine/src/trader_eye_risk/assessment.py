"""Deterministic, fail-closed pre-trade assessment bound to the account risk ledger."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
from typing import Callable

from trader_eye_domain.models import AccountSnapshot, QuoteSnapshot, SymbolSpec

from .cost_model import CostGateStatus, TradeCostInputs, TradeCostReport, evaluate_trade_costs
from .decision import RiskDecision, RiskVerdict
from .ledger import AccountRiskState, RiskLedgerStatus
from .policy import RiskPolicy


@dataclass(frozen=True, slots=True)
class TradeProposal:
    symbol: str
    side: str
    entry_price: Decimal
    stop_loss: Decimal
    observed_at_utc: datetime
    target_price: Decimal | None = None

    def __post_init__(self) -> None:
        if not self.symbol.strip() or self.side not in {"BUY", "SELL"}:
            raise ValueError("symbol and BUY/SELL side are required")
        for name in ("entry_price", "stop_loss"):
            value = getattr(self, name)
            if not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        # Keep take-profit in the bounded proposal, never in caller-controlled cost inputs.
        if self.target_price is not None and (
            not self.target_price.is_finite() or self.target_price <= 0
        ):
            raise ValueError("target_price must be finite and positive when provided")
        if self.target_price is not None and (
            (self.side == "BUY" and self.target_price <= self.entry_price)
            or (self.side == "SELL" and self.target_price >= self.entry_price)
        ):
            raise ValueError("target_price must be beyond entry in the proposal direction")
        if (
            self.observed_at_utc.tzinfo is None
            or self.observed_at_utc.utcoffset() != timezone.utc.utcoffset(self.observed_at_utc)
        ):
            raise ValueError("observed_at_utc must be normalized to UTC")


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    decision: RiskDecision
    approved_volume: Decimal
    estimated_loss_at_stop: Decimal
    estimated_margin: Decimal


def _reject(policy: RiskPolicy, code: str) -> RiskAssessment:
    return RiskAssessment(
        RiskDecision(RiskVerdict.REJECT, (code,), str(policy.version)),
        Decimal("0"), Decimal("0"), Decimal("0"),
    )


def _hold(policy: RiskPolicy, *codes: str) -> RiskAssessment:
    reasons = tuple(dict.fromkeys(code for code in codes if code))
    if not reasons:
        reasons = ("RISK_EVIDENCE_UNAVAILABLE",)
    return RiskAssessment(
        RiskDecision(RiskVerdict.SAFE_HOLD, reasons, str(policy.version)),
        Decimal("0"), Decimal("0"), Decimal("0"),
    )


def assess_trade(
    policy: RiskPolicy,
    account: AccountSnapshot,
    quote: QuoteSnapshot,
    symbol_spec: SymbolSpec,
    account_risk_state: AccountRiskState,
    proposal: TradeProposal,
    now_utc: datetime | None = None,
    max_market_data_age_seconds: int = 5,
    margin_calculator: Callable[[str, str, Decimal, Decimal], Decimal] | None = None,
) -> RiskAssessment:
    """Assess a proposal using the exact policy-bound account ledger state.

    The proposal contains market/order parameters only. Account loss, drawdown,
    open-position count, margin usage and remaining risk capacity are taken from
    the deterministic AccountRiskState, never from an AI-generated proposal.
    """
    now = now_utc or datetime.now(timezone.utc)
    if (
        now.tzinfo is None
        or now.utcoffset() is None
        or now.utcoffset() != timezone.utc.utcoffset(now)
    ):
        return _reject(policy, "CLOCK_NOT_UTC")
    if max_market_data_age_seconds <= 0:
        return _reject(policy, "INVALID_DATA_AGE_LIMIT")
    if policy.kill_switch:
        return _reject(policy, "KILL_SWITCH_ACTIVE")
    if account.login != policy.account_login or account.server != policy.broker_server:
        return _reject(policy, "ACCOUNT_POLICY_MISMATCH")
    if not policy.issued_at_utc <= now < policy.expires_at_utc:
        return _reject(policy, "POLICY_NOT_CURRENT")
    if proposal.symbol.upper() not in policy.allowed_symbols:
        return _reject(policy, "SYMBOL_NOT_ALLOWED")

    if account_risk_state.status is not RiskLedgerStatus.READY:
        return _hold(
            policy, "ACCOUNT_RISK_LEDGER_NOT_READY", *account_risk_state.reason_codes
        )
    if (
        account_risk_state.policy_id != policy.policy_id
        or account_risk_state.policy_version != policy.version
    ):
        return _hold(policy, "ACCOUNT_RISK_POLICY_MISMATCH")
    if (
        account.equity <= 0
        or account_risk_state.account_currency != account.currency
        or account_risk_state.equity != account.equity
        or account_risk_state.margin_utilization_fraction
        != account.margin / account.equity
    ):
        return _hold(policy, "ACCOUNT_RISK_STATE_MISMATCH")
    ledger_time = account_risk_state.calculated_at_utc
    if (
        ledger_time.tzinfo is None
        or ledger_time.utcoffset() != timezone.utc.utcoffset(ledger_time)
    ):
        return _hold(policy, "ACCOUNT_RISK_LEDGER_TIME_INVALID")
    ledger_age = (now - ledger_time).total_seconds()
    if ledger_age < 0 or ledger_age > max_market_data_age_seconds:
        return _hold(policy, "ACCOUNT_RISK_LEDGER_STALE_OR_FUTURE")
    if (
        not isinstance(account_risk_state.daily_loss_fraction, Decimal)
        or not isinstance(account_risk_state.drawdown_fraction, Decimal)
        or not isinstance(account_risk_state.remaining_daily_risk_capacity, Decimal)
        or not isinstance(account_risk_state.remaining_drawdown_capacity, Decimal)
        or not isinstance(account_risk_state.open_position_risk, Decimal)
        or not isinstance(account_risk_state.remaining_open_risk_capacity, Decimal)
        or not isinstance(account_risk_state.open_risk_by_symbol, tuple)
        or not account_risk_state.daily_loss_fraction.is_finite()
        or not account_risk_state.drawdown_fraction.is_finite()
        or not account_risk_state.remaining_daily_risk_capacity.is_finite()
        or not account_risk_state.remaining_drawdown_capacity.is_finite()
        or not account_risk_state.open_position_risk.is_finite()
        or not account_risk_state.remaining_open_risk_capacity.is_finite()
    ):
        return _hold(policy, "ACCOUNT_RISK_METRICS_UNAVAILABLE")
    if (
        account_risk_state.daily_loss_fraction < 0
        or account_risk_state.daily_loss_fraction > 1
        or account_risk_state.drawdown_fraction < 0
        or account_risk_state.drawdown_fraction > 1
        or not isinstance(account_risk_state.new_trade_risk_budget, Decimal)
        or not account_risk_state.new_trade_risk_budget.is_finite()
        or account_risk_state.new_trade_risk_budget < 0
        or not isinstance(account_risk_state.margin_utilization_fraction, Decimal)
        or not account_risk_state.margin_utilization_fraction.is_finite()
        or account_risk_state.margin_utilization_fraction < 0
        or account_risk_state.remaining_daily_risk_capacity < 0
        or account_risk_state.remaining_drawdown_capacity < 0
        or account_risk_state.open_position_risk < 0
        or account_risk_state.remaining_open_risk_capacity < 0
    ):
        return _hold(policy, "ACCOUNT_RISK_METRICS_INVALID")
    symbol_risk_map: dict[str, Decimal] = {}
    for entry in account_risk_state.open_risk_by_symbol:
        if (
            not isinstance(entry, tuple) or len(entry) != 2
            or not isinstance(entry[0], str) or not entry[0]
            or entry[0] != entry[0].upper()
            or not isinstance(entry[1], Decimal)
            or not entry[1].is_finite() or entry[1] < 0
            or entry[0] in symbol_risk_map
        ):
            return _hold(policy, "ACCOUNT_RISK_SYMBOL_EXPOSURE_INVALID")
        symbol_risk_map[entry[0]] = entry[1]
    if sum(symbol_risk_map.values(), Decimal("0")) != account_risk_state.open_position_risk:
        return _hold(policy, "ACCOUNT_RISK_SYMBOL_EXPOSURE_MISMATCH")

    expected_open_risk_capacity = max(
        Decimal("0"),
        account.equity * policy.max_total_open_risk_fraction
        - account_risk_state.open_position_risk,
    )
    if account_risk_state.remaining_open_risk_capacity != expected_open_risk_capacity:
        return _hold(policy, "ACCOUNT_RISK_OPEN_RISK_CAPACITY_MISMATCH")
    if account_risk_state.open_positions >= policy.max_open_positions:
        return _reject(policy, "MAX_OPEN_POSITIONS")
    if account_risk_state.daily_loss_fraction >= policy.max_daily_loss_fraction:
        return _reject(policy, "DAILY_LOSS_LIMIT")
    if account_risk_state.drawdown_fraction >= policy.max_drawdown_fraction:
        return _reject(policy, "DRAWDOWN_LIMIT")
    risk_budget = account_risk_state.new_trade_risk_budget
    if risk_budget > account_risk_state.remaining_daily_risk_capacity:
        return _hold(policy, "ACCOUNT_RISK_DAILY_BUDGET_MISMATCH")
    if risk_budget > account_risk_state.remaining_drawdown_capacity:
        return _hold(policy, "ACCOUNT_RISK_DRAWDOWN_BUDGET_MISMATCH")
    if risk_budget > account_risk_state.remaining_open_risk_capacity:
        return _hold(policy, "ACCOUNT_RISK_OPEN_RISK_BUDGET_MISMATCH")
    symbol_open_risk = symbol_risk_map.get(proposal.symbol, Decimal("0"))
    remaining_symbol_risk_capacity = max(
        Decimal("0"),
        account.equity * policy.max_symbol_open_risk_fraction - symbol_open_risk,
    )
    if risk_budget > account.equity * policy.risk_per_trade_fraction:
        return _hold(policy, "ACCOUNT_RISK_PER_TRADE_BUDGET_MISMATCH")
    # A symbol's remaining concentration headroom may be smaller than the
    # account-wide budget. Size down to that headroom instead of rejecting an
    # otherwise valid opportunity; the final loss can never exceed this cap.
    risk_budget = min(risk_budget, remaining_symbol_risk_capacity)
    if risk_budget <= 0:
        return _hold(policy, "NO_REMAINING_RISK_CAPACITY")

    if quote.symbol != proposal.symbol or symbol_spec.symbol != proposal.symbol:
        return _reject(policy, "SYMBOL_DATA_MISMATCH")
    if symbol_spec.tick_value <= 0 or symbol_spec.tick_size <= 0:
        return _reject(policy, "SYMBOL_TICK_VALUE_UNAVAILABLE")
    quote_age = (now - quote.captured_at_utc).total_seconds()
    account_age = (now - account.captured_at_utc).total_seconds()
    spec_age = (now - symbol_spec.captured_at_utc).total_seconds()
    proposal_age = (now - proposal.observed_at_utc).total_seconds()
    if quote_age < 0 or quote_age > max_market_data_age_seconds:
        return _reject(policy, "MARKET_DATA_STALE_OR_FUTURE")
    if min(account_age, spec_age) < 0 or max(account_age, spec_age) > 30:
        return _reject(policy, "ACCOUNT_OR_SYMBOL_SPEC_STALE")
    if proposal_age < 0 or proposal_age > max_market_data_age_seconds:
        return _reject(policy, "TRADE_PROPOSAL_STALE")

    spread_points = (quote.ask - quote.bid) / symbol_spec.point
    if spread_points > policy.max_spread_points:
        return _reject(policy, "SPREAD_LIMIT")
    expected_entry = quote.ask if proposal.side == "BUY" else quote.bid
    if proposal.entry_price != expected_entry:
        return _reject(policy, "ENTRY_PRICE_NOT_CURRENT")
    if proposal.side == "BUY" and not proposal.stop_loss < proposal.entry_price:
        return _reject(policy, "INVALID_BUY_STOP")
    if proposal.side == "SELL" and not proposal.stop_loss > proposal.entry_price:
        return _reject(policy, "INVALID_SELL_STOP")
    if account.equity <= 0 or account.margin_free <= 0:
        return _reject(policy, "ACCOUNT_CAPACITY_UNAVAILABLE")
    if margin_calculator is None:
        return _hold(policy, "BROKER_MARGIN_CALCULATOR_UNAVAILABLE")

    stop_distance = abs(proposal.entry_price - proposal.stop_loss)
    loss_per_lot = (stop_distance / symbol_spec.tick_size) * symbol_spec.tick_value
    if not loss_per_lot.is_finite() or loss_per_lot <= 0:
        return _reject(policy, "STOP_RISK_UNCALCULABLE")

    raw_volume = risk_budget / loss_per_lot
    step_units = (raw_volume / symbol_spec.volume_step).to_integral_value(rounding=ROUND_DOWN)
    volume = step_units * symbol_spec.volume_step
    max_step_units = (
        symbol_spec.volume_max / symbol_spec.volume_step
    ).to_integral_value(rounding=ROUND_DOWN)
    max_step_volume = max_step_units * symbol_spec.volume_step
    volume = min(volume, max_step_volume)
    if volume < symbol_spec.volume_min:
        return _reject(policy, "MINIMUM_VOLUME_EXCEEDS_RISK_BUDGET")

    try:
        margin = margin_calculator(proposal.symbol, proposal.side, volume, proposal.entry_price)
    except Exception:
        return _hold(policy, "BROKER_MARGIN_CALCULATION_FAILED")
    if not isinstance(margin, Decimal) or not margin.is_finite() or margin <= 0:
        return _hold(policy, "BROKER_MARGIN_RESULT_INVALID")
    if margin > account.margin_free:
        return _reject(policy, "FREE_MARGIN_INSUFFICIENT")
    projected_margin_utilization = (account.margin + margin) / account.equity
    if projected_margin_utilization >= policy.max_margin_utilization_fraction:
        return _reject(policy, "MARGIN_UTILIZATION_LIMIT")
    loss = volume * loss_per_lot
    if loss > risk_budget:
        return _reject(policy, "RISK_BUDGET_EXCEEDED")
    return RiskAssessment(
        RiskDecision(RiskVerdict.APPROVE, (), str(policy.version)),
        volume, loss, margin,
    )



@dataclass(frozen=True, slots=True)
class CostAwareRiskAssessment:
    """Risk sizing and cost evaluation for the exact risk-approved volume."""

    risk_assessment: RiskAssessment
    cost_report: TradeCostReport | None


def assess_trade_with_cost_gate(
    policy: RiskPolicy,
    account: AccountSnapshot,
    quote: QuoteSnapshot,
    symbol_spec: SymbolSpec,
    account_risk_state: AccountRiskState,
    proposal: TradeProposal,
    cost_inputs: TradeCostInputs,
    now_utc: datetime | None = None,
    max_market_data_age_seconds: int = 5,
    margin_calculator: Callable[[str, str, Decimal, Decimal], Decimal] | None = None,
) -> CostAwareRiskAssessment:
    """Run deterministic risk sizing, then price costs on the approved volume.

    The cost gate is never evaluated against a caller-selected volume: after risk
    sizing, its input volume is replaced with the exact approved volume. A missing
    or invalid cost input becomes SAFE_HOLD; an explicit economic/policy failure
    becomes REJECT. This function does not submit or authorize broker orders.
    """
    risk = assess_trade(
        policy,
        account,
        quote,
        symbol_spec,
        account_risk_state,
        proposal,
        now_utc,
        max_market_data_age_seconds,
        margin_calculator,
    )
    if risk.decision.verdict is not RiskVerdict.APPROVE:
        return CostAwareRiskAssessment(risk, None)
    if (
        cost_inputs.symbol != proposal.symbol
        or cost_inputs.direction != proposal.side
    ):
        rejected = RiskAssessment(
            RiskDecision(
                RiskVerdict.REJECT,
                ("COST_INPUT_PROPOSAL_MISMATCH",),
                str(policy.version),
            ),
            Decimal("0"),
            Decimal("0"),
            Decimal("0"),
        )
        return CostAwareRiskAssessment(rejected, None)

    report = evaluate_trade_costs(
        replace(cost_inputs, volume_lots=risk.approved_volume)
    )
    if report.status is CostGateStatus.APPROVED:
        return CostAwareRiskAssessment(risk, report)

    uncertain = any(
        code.startswith((
            "MISSING_COST_OR_EXECUTION_INPUT:",
            "INVALID_DECIMAL_INPUT:",
            "NON_FINITE_INPUT:",
            "INVALID_IDENTITY_INPUT:",
            "INVALID_EXECUTION_METRIC:",
        ))
        or code.endswith("_UNKNOWN")
        or code.endswith("_UNAVAILABLE")
        for code in report.reason_codes
    )
    verdict = RiskVerdict.SAFE_HOLD if uncertain else RiskVerdict.REJECT
    gated = RiskAssessment(
        RiskDecision(verdict, report.reason_codes, str(policy.version)),
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
    )
    return CostAwareRiskAssessment(gated, report)
