from datetime import datetime, timezone
from decimal import Decimal

from trader_eye_domain.history import DealSnapshot
from trader_eye_domain.models import AccountSnapshot, OrderSnapshot, PositionSnapshot
from trader_eye_reconciliation.broker_reconciliation import (
    BrokerReconciliationCode,
    BrokerReconciliationStatus,
    reconcile_broker_state,
)
from trader_eye_reconciliation.execution_state import ExecutionIntent, ExecutionState


NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def account():
    return AccountSnapshot(
        123456, "Demo-Server", "USD", Decimal("10000"), Decimal("10000"),
        Decimal("0"), Decimal("10000"), 100, NOW,
    )


def position(ticket=101):
    return PositionSnapshot(
        ticket, "EURUSD", "BUY", Decimal("0.10"), Decimal("1.1000"),
        Decimal("1.0950"), Decimal("1.1100"), Decimal("2"), NOW, 101,
    )


def order(ticket=201):
    return OrderSnapshot(
        ticket, "EURUSD", "BUY_LIMIT", Decimal("0.10"), Decimal("0.10"),
        Decimal("1.0900"), Decimal("1.0850"), Decimal("1.1000"), NOW,
    )


def deal(
    ticket=301, order_ticket=201, position_id=101, deal_type="0",
    entry_type="0", symbol="EURUSD",
):
    return DealSnapshot(
        ticket, order_ticket, position_id, symbol, deal_type, entry_type,
        Decimal("0.10"), Decimal("1.1000"), Decimal("-0.05"), Decimal("0"),
        Decimal("2"), Decimal("0"), NOW, int(NOW.timestamp() * 1000), 0, 0,
    )


def intent(state=ExecutionState.BROKER_STATE_VERIFIED, broker_order_id="201", key="intent-1"):
    return ExecutionIntent(
        idempotency_key=key, intent_hash="a" * 64,
        intent={"symbol": "EURUSD", "side": "BUY"}, state=state,
        broker_order_id=broker_order_id, updated_at_utc=NOW,
    )


def reconcile(**overrides):
    values = {
        "account": account(), "positions": (position(),),
        "active_orders": (order(),), "historical_orders": (),
        "deals": (deal(),), "intents": (intent(),),
        "history_complete": True, "positions_complete": True, "now_utc": NOW,
    }
    values.update(overrides)
    return reconcile_broker_state(**values)


def test_complete_broker_evidence_matches_intent_order_deal_and_position():
    report = reconcile()
    assert report.status is BrokerReconciliationStatus.CONSISTENT
    assert report.is_consistent
    assert report.matched_intent_keys == ("intent-1",)
    assert report.issues == ()


def test_incomplete_history_always_fails_closed_even_with_no_trade_activity():
    report = reconcile(
        positions=(), active_orders=(), deals=(), intents=(), history_complete=False,
    )
    assert report.status is BrokerReconciliationStatus.SAFE_HOLD
    assert report.issues[0].code is BrokerReconciliationCode.BROKER_HISTORY_INCOMPLETE


def test_unmatched_broker_order_and_deal_are_not_assumed_to_be_bot_trades():
    report = reconcile(
        active_orders=(order(201), order(202)),
        deals=(deal(), deal(302, 999, None)),
    )
    codes = {item.code for item in report.issues}
    assert report.status is BrokerReconciliationStatus.SAFE_HOLD
    assert BrokerReconciliationCode.UNMATCHED_BROKER_ORDER in codes
    assert BrokerReconciliationCode.UNMATCHED_BROKER_DEAL in codes


def test_unknown_submission_with_no_ticket_is_never_assumed_rejected():
    report = reconcile(
        positions=(), active_orders=(), deals=(),
        intents=(intent(ExecutionState.SUBMISSION_UNKNOWN, None),),
    )
    assert report.status is BrokerReconciliationStatus.SAFE_HOLD
    assert any(item.code is BrokerReconciliationCode.INTENT_SUBMISSION_UNRESOLVED for item in report.issues)


def test_evidence_for_unknown_submission_requires_guarded_state_advance():
    report = reconcile(intents=(intent(ExecutionState.SUBMISSION_UNKNOWN),))
    assert report.status is BrokerReconciliationStatus.SAFE_HOLD
    assert any(
        item.code is BrokerReconciliationCode.INTENT_EVIDENCE_FOUND_NEEDS_STATE_ADVANCE
        for item in report.issues
    )


def test_rejected_intent_with_matching_broker_order_is_a_conflict():
    report = reconcile(intents=(intent(ExecutionState.REJECTED_BY_BROKER),))
    assert any(
        item.code is BrokerReconciliationCode.REJECTED_INTENT_HAS_BROKER_EVIDENCE
        for item in report.issues
    )


def test_cashflow_and_known_nontrading_deals_are_not_unmatched_trade_activity():
    report = reconcile(
        positions=(), active_orders=(), intents=(),
        deals=(deal(401, None, None, "2"), deal(402, None, None, "7")),
    )
    assert report.status is BrokerReconciliationStatus.CONSISTENT
    assert report.issues == ()


def test_position_without_deal_link_is_critical_when_history_is_complete():
    report = reconcile(deals=())
    assert report.status is BrokerReconciliationStatus.SAFE_HOLD
    assert any(
        item.code is BrokerReconciliationCode.POSITION_WITHOUT_DEAL_LINK
        for item in report.issues
    )


def test_duplicate_broker_ticket_is_reported_and_fails_closed():
    report = reconcile(active_orders=(order(201), order(201)))
    assert report.status is BrokerReconciliationStatus.SAFE_HOLD
    assert any(
        item.code is BrokerReconciliationCode.DUPLICATE_BROKER_ORDER_TICKET
        for item in report.issues
    )



def test_position_deal_link_uses_mt5_position_identifier_not_ticket():
    report = reconcile(positions=(position(ticket=111),))
    assert report.status is BrokerReconciliationStatus.CONSISTENT
    assert report.matched_intent_keys == ("intent-1",)


def test_missing_mt5_position_identifier_fails_closed():
    unlinked = PositionSnapshot(
        101, "EURUSD", "BUY", Decimal("0.10"), Decimal("1.1000"),
        Decimal("1.0950"), Decimal("1.1100"), Decimal("2"), NOW,
    )
    report = reconcile(positions=(unlinked,))
    assert report.status is BrokerReconciliationStatus.SAFE_HOLD
    assert any(
        item.code is BrokerReconciliationCode.POSITION_IDENTIFIER_UNAVAILABLE
        for item in report.issues
    )



def test_open_position_requires_an_opening_or_inout_deal_not_only_a_close():
    report = reconcile(deals=(deal(entry_type="1"),))
    assert report.status is BrokerReconciliationStatus.SAFE_HOLD
    assert any(
        item.code is BrokerReconciliationCode.POSITION_OPENING_DEAL_LINK_MISSING
        for item in report.issues
    )


def test_position_identifier_link_cannot_cross_symbol_boundaries():
    report = reconcile(deals=(deal(symbol="GBPUSD"),))
    assert report.status is BrokerReconciliationStatus.SAFE_HOLD
    assert any(
        item.code is BrokerReconciliationCode.POSITION_DEAL_SYMBOL_MISMATCH
        for item in report.issues
    )



def test_nontrading_cost_with_position_id_does_not_corrupt_position_origin_link():
    commission = deal(
        ticket=302,
        order_ticket=None,
        position_id=101,
        deal_type="7",
        symbol="",
    )
    report = reconcile(deals=(deal(), commission))
    assert report.status is BrokerReconciliationStatus.CONSISTENT
    assert report.issues == ()
