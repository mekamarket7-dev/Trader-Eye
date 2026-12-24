from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.models import (
    AccountSnapshot, OrderSnapshot, PositionSnapshot, QuoteSnapshot, SymbolSpec,
)
from trader_eye_risk.ledger import (
    DealCategory,
    RiskLedgerDeal,
    RiskLedgerStatus,
    calculate_account_risk_state,
)
from trader_eye_risk.policy import RiskPolicy


NOW = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
DAY_START = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)


def policy(**overrides):
    values = {
        "policy_id": "ledger-policy", "version": 1, "account_login": 123456,
        "broker_server": "Demo-Server", "issued_at_utc": NOW - timedelta(minutes=5),
        "expires_at_utc": NOW + timedelta(hours=1), "allowed_symbols": ("EURUSD",),
        "risk_per_trade_fraction": Decimal("0.01"),
        "max_daily_loss_fraction": Decimal("0.03"),
        "max_drawdown_fraction": Decimal("0.10"),
        "max_spread_points": Decimal("30"),
        "max_margin_utilization_fraction": Decimal("0.50"),
        "max_total_open_risk_fraction": Decimal("0.02"),
        "max_symbol_open_risk_fraction": Decimal("0.015"),
        "max_open_positions": 5, "kill_switch": False,
    }
    values.update(overrides)
    return RiskPolicy(**values)


def account(equity="10000", margin="0", captured_at=NOW):
    return AccountSnapshot(
        login=123456, server="Demo-Server", currency="USD",
        balance=Decimal(equity), equity=Decimal(equity), margin=Decimal(margin),
        margin_free=Decimal(equity) - Decimal(margin), leverage=100,
        captured_at_utc=captured_at,
    )


def eurusd_spec(symbol="EURUSD"):
    return SymbolSpec(
        symbol=symbol, digits=5, point=Decimal("0.00001"),
        tick_size=Decimal("0.00001"), tick_value=Decimal("1"),
        contract_size=Decimal("100000"), volume_min=Decimal("0.01"),
        volume_max=Decimal("100"), volume_step=Decimal("0.01"),
        trade_mode=4, captured_at_utc=NOW,
    )


def eurusd_quote(bid="1.10000", ask="1.10002", captured_at=NOW, symbol="EURUSD"):
    return QuoteSnapshot(
        symbol=symbol, bid=Decimal(bid), ask=Decimal(ask),
        time_msc=1_000, captured_at_utc=captured_at,
    )


def position(ticket=11, stop="1.09500", side="BUY", volume="0.20", symbol="EURUSD"):
    return PositionSnapshot(
        ticket=ticket, symbol=symbol, side=side, volume=Decimal(volume),
        price_open=Decimal("1.10000"), stop_loss=Decimal(stop),
        take_profit=Decimal("1.11000"), profit=Decimal("0"),
        time_utc=NOW - timedelta(minutes=10),
    )


def risk_args(**overrides):
    args = {
        "policy": policy(), "account": account(), "positions": (),
        "symbol_specs": {"EURUSD": eurusd_spec(), "GBPUSD": eurusd_spec("GBPUSD")},
        "quotes": {"EURUSD": eurusd_quote(), "GBPUSD": eurusd_quote(symbol="GBPUSD")},
        "deals": (),
        "day_start_utc": DAY_START, "day_open_equity": Decimal("10000"),
        "cashflow_adjusted_high_watermark_equity": Decimal("10000"),
        "history_complete": True, "positions_complete": True, "now_utc": NOW,
        "positions_observed_at_utc": NOW,
    }
    args.update(overrides)
    return args


def calculate(**overrides):
    args = risk_args(**overrides)
    args.setdefault("high_watermark_valid", True)
    return calculate_account_risk_state(**args)


def test_dynamic_budget_uses_current_equity_and_daily_capacity():
    state = calculate(account=account("12000"), day_open_equity=Decimal("10000"))
    assert state.status is RiskLedgerStatus.READY
    assert state.policy_id == "ledger-policy"
    assert state.policy_version == 1
    assert state.new_trade_risk_budget == Decimal("120.00")
    assert state.daily_loss_fraction == Decimal("0")


def test_cash_deposit_does_not_mask_or_create_trading_pnl():
    deposit = RiskLedgerDeal(
        "deposit-1", NOW - timedelta(hours=1), Decimal("500"), "USD", DealCategory.CASH_FLOW,
    )
    state = calculate(account=account("10500"), deals=(deposit,))
    assert state.status is RiskLedgerStatus.READY
    assert state.daily_net_pnl == Decimal("0")
    assert state.daily_loss_fraction == Decimal("0")


def test_cash_withdrawal_is_not_mistaken_for_trading_loss():
    withdrawal = RiskLedgerDeal(
        "withdrawal-1", NOW - timedelta(hours=1), Decimal("-500"), "USD", DealCategory.CASH_FLOW,
    )
    state = calculate(account=account("9500"), deals=(withdrawal,))
    assert state.status is RiskLedgerStatus.READY
    assert state.daily_net_pnl == Decimal("0")


def test_daily_loss_limit_fails_closed_after_cashflow_adjustment():
    deposit = RiskLedgerDeal(
        "deposit-2", NOW - timedelta(hours=1), Decimal("500"), "USD", DealCategory.CASH_FLOW,
    )
    state = calculate(account=account("9700"), deals=(deposit,))
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "DAILY_LOSS_LIMIT" in state.reason_codes
    assert state.new_trade_risk_budget == Decimal("0")


def test_open_position_risk_is_reserved_from_current_liquidation_quote():
    state = calculate(positions=(position(),))
    assert state.status is RiskLedgerStatus.READY
    assert state.open_position_risk == Decimal("100.00")
    assert state.remaining_daily_risk_capacity == Decimal("200.00")
    assert state.new_trade_risk_budget == Decimal("100.00")


def test_position_risk_moves_with_current_quote_not_entry_price():
    state = calculate(
        positions=(position(),),
        quotes={"EURUSD": eurusd_quote(bid="1.09800", ask="1.09802")},
    )
    assert state.status is RiskLedgerStatus.READY
    assert state.open_position_risk == Decimal("60.00")


def test_unprotected_position_fails_closed():
    state = calculate(positions=(position(stop="0"),))
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "UNPROTECTED_OPEN_POSITION" in state.reason_codes


def test_stop_breached_by_current_quote_fails_closed():
    state = calculate(
        positions=(position(),),
        quotes={"EURUSD": eurusd_quote(bid="1.09490", ask="1.09492")},
    )
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "OPEN_POSITION_STOP_BREACHED_OR_INVALID" in state.reason_codes


def test_missing_or_stale_position_quote_fails_closed():
    missing = calculate(positions=(position(),), quotes={})
    stale_quote = replace(eurusd_quote(), captured_at_utc=NOW - timedelta(seconds=10))
    stale = calculate(positions=(position(),), quotes={"EURUSD": stale_quote})
    assert "OPEN_POSITION_QUOTE_MISSING" in missing.reason_codes
    assert "OPEN_POSITION_QUOTE_STALE_OR_FUTURE" in stale.reason_codes


def test_incomplete_broker_evidence_fails_closed():
    state = calculate(history_complete=False)
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "BROKER_HISTORY_INCOMPLETE" in state.reason_codes


def test_incomplete_position_evidence_fails_closed():
    state = calculate(positions_complete=False)
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "BROKER_POSITIONS_INCOMPLETE" in state.reason_codes


def test_stale_account_or_positions_snapshot_fails_closed():
    stale_account = calculate(account=account(captured_at=NOW - timedelta(seconds=31)))
    stale_positions = calculate(positions_observed_at_utc=NOW - timedelta(seconds=31))
    assert "ACCOUNT_SNAPSHOT_STALE_OR_FUTURE" in stale_account.reason_codes
    assert "POSITIONS_SNAPSHOT_STALE_OR_FUTURE" in stale_positions.reason_codes


def test_margin_utilization_and_open_position_count_are_hard_limits():
    margin = calculate(account=account(margin="6000"))
    crowded = calculate(
        policy=policy(max_open_positions=2),
        positions=(position(1), position(2)),
    )
    assert "MARGIN_UTILIZATION_LIMIT" in margin.reason_codes
    assert "MAX_OPEN_POSITIONS" in crowded.reason_codes


def test_duplicate_open_position_ticket_fails_closed():
    item = position()
    state = calculate(positions=(item, item))
    assert "DUPLICATE_OPEN_POSITION_TICKET" in state.reason_codes


def test_drawdown_is_measured_from_cashflow_adjusted_high_watermark():
    state = calculate(
        account=account("8800"),
        cashflow_adjusted_high_watermark_equity=Decimal("10000"),
    )
    assert state.drawdown_fraction == Decimal("0.12")
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "DRAWDOWN_LIMIT" in state.reason_codes


def test_duplicate_deal_idempotency_key_fails_closed():
    deal = RiskLedgerDeal(
        "same-ticket", NOW - timedelta(minutes=1), Decimal("10"), "USD", DealCategory.TRADING,
    )
    state = calculate(deals=(deal, deal))
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "DUPLICATE_LEDGER_DEAL" in state.reason_codes


def test_unknown_nonzero_deal_component_fails_closed():
    deal = RiskLedgerDeal(
        "unknown-ticket", NOW - timedelta(minutes=1), Decimal("5"), "USD", DealCategory.OTHER,
    )
    state = calculate(deals=(deal,))
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "UNCLASSIFIED_BROKER_DEAL" in state.reason_codes


def test_wrong_deal_currency_fails_closed():
    deal = RiskLedgerDeal(
        "eur-ticket", NOW - timedelta(minutes=1), Decimal("5"), "EUR", DealCategory.TRADING,
    )
    state = calculate(deals=(deal,))
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "DEAL_CURRENCY_MISMATCH" in state.reason_codes



def test_high_watermark_continuity_loss_blocks_new_trade_budget():
    state = calculate(high_watermark_valid=False)
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "HIGH_WATERMARK_CONTINUITY_LOST" in state.reason_codes
    assert state.new_trade_risk_budget == Decimal("0")


def test_missing_high_watermark_continuity_fails_closed_by_default():
    state = calculate_account_risk_state(**risk_args())
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "HIGH_WATERMARK_CONTINUITY_LOST" in state.reason_codes
    assert state.new_trade_risk_budget == Decimal("0")


def test_safe_hold_marks_unavailable_risk_metrics_as_unknown_not_zero():
    state = calculate(history_complete=False)
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert state.daily_net_pnl is None
    assert state.daily_loss_amount is None
    assert state.drawdown_fraction is None
    assert state.open_position_risk is None
    assert state.remaining_daily_risk_capacity is None
    assert state.remaining_drawdown_capacity is None
    assert state.new_trade_risk_budget == Decimal("0")



def test_non_trading_cost_is_not_double_counted_outside_equity():
    commission_and_swap = RiskLedgerDeal(
        "cost-1", NOW - timedelta(hours=1), Decimal("-100"), "USD",
        DealCategory.NON_TRADING_COST,
    )
    state = calculate(
        account=account("9900"),
        deals=(commission_and_swap,),
    )
    assert state.status is RiskLedgerStatus.READY
    # MT5 account equity already reflects commission/swap; do not subtract deal cost twice.
    assert state.daily_net_pnl == Decimal("-100")
    assert state.daily_loss_amount == Decimal("100")



def test_any_pending_order_fails_closed_until_its_fill_risk_is_reserved():
    pending = OrderSnapshot(
        ticket=99,
        symbol="EURUSD",
        order_type="BUY_LIMIT",
        volume_initial=Decimal("0.10"),
        volume_current=Decimal("0.10"),
        price_open=Decimal("1.09500"),
        stop_loss=Decimal("1.09000"),
        take_profit=Decimal("1.10500"),
        time_setup_utc=NOW - timedelta(minutes=1),
    )
    state = calculate(pending_orders=(pending,))
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "PENDING_ORDERS_RISK_UNQUALIFIED" in state.reason_codes
    assert state.new_trade_risk_budget == Decimal("0")


def test_new_trade_budget_is_capped_by_remaining_maximum_drawdown_headroom():
    state = calculate(
        account=account("9050"),
        day_open_equity=Decimal("9050"),
        cashflow_adjusted_high_watermark_equity=Decimal("10000"),
    )
    assert state.status is RiskLedgerStatus.READY
    assert state.drawdown_amount == Decimal("950")
    assert state.remaining_drawdown_capacity == Decimal("50")
    assert state.remaining_daily_risk_capacity == Decimal("271.50")
    assert state.new_trade_risk_budget == Decimal("50")



def test_ledger_deal_rejects_unrecognized_category_instead_of_ignoring_amount():
    with pytest.raises(ValueError, match="recognized DealCategory"):
        RiskLedgerDeal(
            "unknown-category",
            NOW - timedelta(minutes=1),
            Decimal("-500"),
            "USD",
            "UNKNOWN",  # type: ignore[arg-type]
        )


def test_ledger_deal_rejects_non_decimal_amount_and_invalid_identity():
    with pytest.raises(ValueError, match="finite Decimal"):
        RiskLedgerDeal(
            "bad-amount",
            NOW - timedelta(minutes=1),
            100,  # type: ignore[arg-type]
            "USD",
            DealCategory.TRADING,
        )
    with pytest.raises(ValueError, match="idempotency_key"):
        RiskLedgerDeal(
            "", NOW - timedelta(minutes=1), Decimal("1"), "USD", DealCategory.TRADING,
        )



def test_dynamic_budget_is_capped_by_remaining_total_open_risk_capacity():
    state = calculate(positions=(position(volume="0.30"),))
    assert state.status is RiskLedgerStatus.READY
    assert state.open_position_risk == Decimal("150.00")
    assert state.remaining_open_risk_capacity == Decimal("50.00")
    assert state.new_trade_risk_budget == Decimal("50.00")


def test_open_position_risk_above_policy_total_cap_fails_closed():
    state = calculate(positions=(
        position(volume="0.30"),
        position(ticket=12, volume="0.30", symbol="GBPUSD"),
    ))
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert state.open_position_risk == Decimal("300.00")
    assert "MAX_TOTAL_OPEN_RISK_EXCEEDED" in state.reason_codes
    assert state.new_trade_risk_budget == Decimal("0")


def test_policy_total_open_risk_cap_must_cover_one_trade_but_not_exceed_daily_limit():
    with pytest.raises(ValueError, match="below risk_per_trade_fraction"):
        policy(
            max_total_open_risk_fraction=Decimal("0.005"),
            max_symbol_open_risk_fraction=Decimal("0.005"),
        )
    with pytest.raises(ValueError, match="cannot exceed max_daily_loss_fraction"):
        policy(max_total_open_risk_fraction=Decimal("0.04"))



def test_ledger_reports_open_risk_by_symbol_and_blocks_symbol_concentration():
    within_cap = calculate(positions=(position(volume="0.30"),))
    assert within_cap.status is RiskLedgerStatus.READY
    assert within_cap.open_risk_by_symbol == (("EURUSD", Decimal("150.00")),)

    over_cap = calculate(positions=(position(volume="0.40"),))
    assert over_cap.status is RiskLedgerStatus.SAFE_HOLD
    assert "MAX_SYMBOL_OPEN_RISK_EXCEEDED" in over_cap.reason_codes
    assert over_cap.new_trade_risk_budget == Decimal("0")


def test_policy_symbol_open_risk_cap_is_bounded_by_per_trade_and_total_caps():
    with pytest.raises(ValueError, match="below risk_per_trade_fraction"):
        policy(max_symbol_open_risk_fraction=Decimal("0.005"))
    with pytest.raises(ValueError, match="cannot exceed max_total_open_risk_fraction"):
        policy(max_symbol_open_risk_fraction=Decimal("0.03"))



def test_ledger_rejects_non_boolean_evidence_completeness_flags():
    with pytest.raises(ValueError, match="must be booleans"):
        calculate_account_risk_state(**risk_args(history_complete=1))
    with pytest.raises(ValueError, match="must be booleans"):
        calculate_account_risk_state(**risk_args(positions_complete="yes"))


def test_ledger_rejects_non_integer_evidence_age_limits():
    with pytest.raises(ValueError, match="positive integers"):
        calculate_account_risk_state(**risk_args(max_quote_age_seconds=True))
    with pytest.raises(ValueError, match="positive integers"):
        calculate_account_risk_state(**risk_args(max_account_snapshot_age_seconds=1.5))


def test_high_watermark_below_day_open_equity_fails_closed():
    state = calculate(
        day_open_equity=Decimal("10000"),
        cashflow_adjusted_high_watermark_equity=Decimal("9500"),
    )
    assert state.status is RiskLedgerStatus.SAFE_HOLD
    assert "HIGH_WATERMARK_BELOW_DAY_OPEN_EQUITY" in state.reason_codes
    assert state.new_trade_risk_budget == Decimal("0")


def test_ledger_requires_decimal_equity_anchors():
    with pytest.raises(ValueError, match="finite positive Decimal"):
        calculate_account_risk_state(**risk_args(day_open_equity=10000))  # type: ignore[arg-type]
