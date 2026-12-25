from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.models import AccountSnapshot, QuoteSnapshot, SymbolSpec
from trader_eye_risk.assessment import (
    TradeProposal,
    assess_trade,
    assess_trade_with_cost_gate,
)
from trader_eye_risk.cost_model import CostGateStatus, TradeCostInputs
from trader_eye_risk.decision import RiskVerdict
from trader_eye_risk.ledger import AccountRiskState, RiskLedgerStatus
from trader_eye_risk.policy import RiskPolicy


NOW = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)


def make_policy(**overrides):
    values = {
        "policy_id": "demo-policy", "version": 1, "account_login": 123456,
        "broker_server": "Demo-Server", "issued_at_utc": NOW - timedelta(minutes=1),
        "expires_at_utc": NOW + timedelta(hours=1), "allowed_symbols": ("EURUSD",),
        "risk_per_trade_fraction": Decimal("0.01"),
        "max_daily_loss_fraction": Decimal("0.03"),
        "max_drawdown_fraction": Decimal("0.10"),
        "max_spread_points": Decimal("30"),
        "max_margin_utilization_fraction": Decimal("0.50"),
        "max_total_open_risk_fraction": Decimal("0.02"),
        "max_symbol_open_risk_fraction": Decimal("0.015"),
        "max_open_positions": 3, "kill_switch": False,
    }
    values.update(overrides)
    return RiskPolicy(**values)


def inputs(margin="0"):
    account = AccountSnapshot(
        login=123456, server="Demo-Server", currency="USD",
        balance=Decimal("10000"), equity=Decimal("10000"),
        margin=Decimal(margin), margin_free=Decimal("10000") - Decimal(margin),
        leverage=100, captured_at_utc=NOW,
    )
    quote = QuoteSnapshot(
        symbol="EURUSD", bid=Decimal("1.0999"), ask=Decimal("1.1000"),
        time_msc=1798106400000, captured_at_utc=NOW,
    )
    spec = SymbolSpec(
        symbol="EURUSD", digits=5, point=Decimal("0.00001"),
        tick_size=Decimal("0.00001"), tick_value=Decimal("1"),
        contract_size=Decimal("100000"), volume_min=Decimal("0.01"),
        volume_max=Decimal("100"), volume_step=Decimal("0.01"),
        trade_mode=4, captured_at_utc=NOW,
    )
    proposal = TradeProposal(
        symbol="EURUSD", side="BUY", entry_price=Decimal("1.1000"),
        stop_loss=Decimal("1.0950"), observed_at_utc=NOW,
    )
    return account, quote, spec, proposal


def ledger_state(policy=None, **overrides):
    selected_policy = policy or make_policy()
    values = {
        "status": RiskLedgerStatus.READY,
        "policy_id": selected_policy.policy_id,
        "policy_version": selected_policy.version,
        "reason_codes": (),
        "account_currency": "USD",
        "equity": Decimal("10000"),
        "margin_utilization_fraction": Decimal("0"),
        "daily_net_pnl": Decimal("0"),
        "daily_loss_amount": Decimal("0"),
        "daily_loss_fraction": Decimal("0"),
        "drawdown_amount": Decimal("0"),
        "drawdown_fraction": Decimal("0"),
        "open_position_risk": Decimal("0"),
        "remaining_daily_risk_capacity": Decimal("500"),
        "remaining_drawdown_capacity": Decimal("500"),
        "remaining_open_risk_capacity": Decimal("200"),
        "open_risk_by_symbol": (),
        "new_trade_risk_budget": Decimal("100"),
        "open_positions": 0,
        "calculated_at_utc": NOW,
    }
    values.update(overrides)
    return AccountRiskState(**values)


def assess(*, policy=None, risk_state=None, margin="0", quote=None, spec=None, proposal=None, now=NOW, margin_calculator=None):
    selected_policy = policy or make_policy()
    account, default_quote, default_spec, default_proposal = inputs(margin)
    return assess_trade(
        selected_policy,
        account,
        quote or default_quote,
        spec or default_spec,
        risk_state or ledger_state(selected_policy),
        proposal or default_proposal,
        now,
        margin_calculator=margin_calculator or (
            lambda symbol, side, volume, price: volume * Decimal("1100")
        ),
    )


def test_risk_engine_uses_policy_bound_ledger_budget_for_step_aligned_volume():
    result = assess()
    assert result.decision.verdict is RiskVerdict.APPROVE
    assert result.approved_volume == Decimal("0.20")
    assert result.estimated_loss_at_stop == Decimal("100.00")
    assert result.estimated_margin == Decimal("220.00")


def test_remaining_account_risk_capacity_caps_proposed_volume():
    result = assess(risk_state=ledger_state(new_trade_risk_budget=Decimal("50")))
    assert result.decision.verdict is RiskVerdict.APPROVE
    assert result.approved_volume == Decimal("0.10")
    assert result.estimated_loss_at_stop == Decimal("50.00")


def test_kill_switch_fails_closed():
    result = assess(policy=make_policy(kill_switch=True))
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("KILL_SWITCH_ACTIVE",)


def test_account_binding_mismatch_fails_closed():
    result = assess(policy=make_policy(account_login=999))
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("ACCOUNT_POLICY_MISMATCH",)


def test_stale_market_data_fails_closed():
    _, quote, _, _ = inputs()
    stale = replace(quote, captured_at_utc=NOW - timedelta(seconds=6))
    result = assess(quote=stale)
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("MARKET_DATA_STALE_OR_FUTURE",)


def test_spread_limit_fails_closed():
    _, quote, _, _ = inputs()
    wide = replace(quote, bid=Decimal("1.0990"), ask=Decimal("1.1000"))
    result = assess(quote=wide)
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("SPREAD_LIMIT",)


def test_invalid_stop_direction_fails_closed():
    _, _, _, proposal = inputs()
    invalid = replace(proposal, stop_loss=Decimal("1.1010"))
    result = assess(proposal=invalid)
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("INVALID_BUY_STOP",)


def test_stale_account_snapshot_fails_closed():
    account, quote, spec, proposal = inputs()
    stale_account = replace(account, captured_at_utc=NOW - timedelta(minutes=1))
    result = assess_trade(
        make_policy(), stale_account, quote, spec, ledger_state(), proposal, NOW
    )
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("ACCOUNT_OR_SYMBOL_SPEC_STALE",)


def test_safe_hold_ledger_never_approves_a_trade():
    state = ledger_state(
        status=RiskLedgerStatus.SAFE_HOLD,
        reason_codes=("BROKER_HISTORY_INCOMPLETE",),
        new_trade_risk_budget=Decimal("0"),
    )
    result = assess(risk_state=state)
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert "BROKER_HISTORY_INCOMPLETE" in result.decision.reason_codes
    assert result.approved_volume == Decimal("0")


def test_ledger_from_another_policy_version_fails_closed():
    state = ledger_state(policy=make_policy(version=2))
    result = assess(risk_state=state)
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("ACCOUNT_RISK_POLICY_MISMATCH",)


def test_stale_account_risk_ledger_fails_closed():
    state = ledger_state(calculated_at_utc=NOW - timedelta(seconds=6))
    result = assess(risk_state=state)
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("ACCOUNT_RISK_LEDGER_STALE_OR_FUTURE",)


def test_account_risk_ledger_equity_or_margin_mismatch_fails_closed():
    state = ledger_state(margin_utilization_fraction=Decimal("0.02"))
    result = assess(risk_state=state, margin="100")
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("ACCOUNT_RISK_STATE_MISMATCH",)


def test_daily_loss_and_drawdown_limits_are_read_from_account_ledger():
    daily_loss = assess(risk_state=ledger_state(daily_loss_fraction=Decimal("0.03")))
    drawdown = assess(risk_state=ledger_state(drawdown_fraction=Decimal("0.10")))
    assert daily_loss.decision.reason_codes == ("DAILY_LOSS_LIMIT",)
    assert drawdown.decision.reason_codes == ("DRAWDOWN_LIMIT",)


def test_open_position_limit_is_read_from_account_ledger():
    result = assess(
        policy=make_policy(max_open_positions=2),
        risk_state=ledger_state(open_positions=2),
    )
    assert result.decision.reason_codes == ("MAX_OPEN_POSITIONS",)


def test_projected_margin_includes_existing_margin_before_approval():
    result = assess(
        margin="4900",
        risk_state=ledger_state(margin_utilization_fraction=Decimal("0.49")),
    )
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("MARGIN_UTILIZATION_LIMIT",)


def test_entry_must_match_current_executable_quote_side():
    _, _, _, proposal = inputs()
    stale_entry = replace(proposal, entry_price=Decimal("1.0999"))
    result = assess(proposal=stale_entry)
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("ENTRY_PRICE_NOT_CURRENT",)


def test_zero_remaining_risk_capacity_returns_safe_hold():
    result = assess(risk_state=ledger_state(new_trade_risk_budget=Decimal("0")))
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("NO_REMAINING_RISK_CAPACITY",)


def test_unavailable_ledger_metrics_return_safe_hold():
    state = ledger_state(daily_loss_fraction=None)
    result = assess(risk_state=state)
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("ACCOUNT_RISK_METRICS_UNAVAILABLE",)


def test_trade_proposal_rejects_non_finite_or_non_positive_prices():
    with pytest.raises(ValueError, match="entry_price"):
        TradeProposal(
            symbol="EURUSD", side="BUY", entry_price=Decimal("NaN"),
            stop_loss=Decimal("1.09"), observed_at_utc=NOW,
        )



def test_margin_is_calculated_by_broker_for_the_final_risk_sized_volume():
    calls = []
    def calculate_margin(symbol, side, volume, price):
        calls.append((symbol, side, volume, price))
        return Decimal("250")
    account, quote, spec, proposal = inputs()
    result = assess_trade(
        make_policy(), account, quote, spec, ledger_state(), proposal, NOW,
        margin_calculator=calculate_margin,
    )
    assert result.decision.verdict is RiskVerdict.APPROVE
    assert calls == [("EURUSD", "BUY", Decimal("0.20"), Decimal("1.1000"))]
    assert result.estimated_margin == Decimal("250")


def test_missing_broker_margin_calculator_returns_safe_hold():
    account, quote, spec, proposal = inputs()
    result = assess_trade(make_policy(), account, quote, spec, ledger_state(), proposal, NOW)
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("BROKER_MARGIN_CALCULATOR_UNAVAILABLE",)


def test_invalid_broker_margin_result_returns_safe_hold():
    result = assess(margin_calculator=lambda *_: Decimal("NaN"))
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("BROKER_MARGIN_RESULT_INVALID",)


def test_broker_margin_above_free_margin_is_rejected():
    result = assess(
        margin="9900",
        risk_state=ledger_state(margin_utilization_fraction=Decimal("0.99")),
        margin_calculator=lambda *_: Decimal("200"),
    )
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("FREE_MARGIN_INSUFFICIENT",)


def test_broker_margin_api_exception_returns_safe_hold():
    def unavailable(*_):
        raise RuntimeError("broker margin calculation unavailable")
    result = assess(margin_calculator=unavailable)
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("BROKER_MARGIN_CALCULATION_FAILED",)



def test_assessor_rejects_missing_drawdown_headroom_metric():
    result = assess(risk_state=ledger_state(remaining_drawdown_capacity=None))
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("ACCOUNT_RISK_METRICS_UNAVAILABLE",)


def test_assessor_never_approves_more_than_remaining_drawdown_headroom():
    result = assess(
        risk_state=ledger_state(
            new_trade_risk_budget=Decimal("100"),
            remaining_drawdown_capacity=Decimal("50"),
        )
    )
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("ACCOUNT_RISK_DRAWDOWN_BUDGET_MISMATCH",)



def test_assessor_rejects_missing_daily_risk_capacity_metric():
    result = assess(risk_state=ledger_state(remaining_daily_risk_capacity=None))
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("ACCOUNT_RISK_METRICS_UNAVAILABLE",)


def test_assessor_never_approves_more_than_remaining_daily_capacity():
    result = assess(
        risk_state=ledger_state(
            new_trade_risk_budget=Decimal("100"),
            remaining_daily_risk_capacity=Decimal("50"),
        )
    )
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("ACCOUNT_RISK_DAILY_BUDGET_MISMATCH",)


def test_assessor_never_approves_more_than_policy_per_trade_equity_cap():
    result = assess(
        risk_state=ledger_state(new_trade_risk_budget=Decimal("150"))
    )
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("ACCOUNT_RISK_PER_TRADE_BUDGET_MISMATCH",)



def test_pretrade_assessment_rejects_budget_above_remaining_total_open_risk():
    result = assess(
        risk_state=ledger_state(
            new_trade_risk_budget=Decimal("50"),
            open_position_risk=Decimal("175"),
            remaining_open_risk_capacity=Decimal("25"),
            open_risk_by_symbol=(("EURUSD", Decimal("175")),),
        )
    )
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert "ACCOUNT_RISK_OPEN_RISK_BUDGET_MISMATCH" in result.decision.reason_codes


def test_pretrade_assessment_rejects_forged_open_risk_capacity():
    result = assess(
        risk_state=ledger_state(
            open_position_risk=Decimal("50"),
            remaining_open_risk_capacity=Decimal("200"),
            open_risk_by_symbol=(("EURUSD", Decimal("50")),),
        )
    )
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert "ACCOUNT_RISK_OPEN_RISK_CAPACITY_MISMATCH" in result.decision.reason_codes



def test_pretrade_assessment_applies_symbol_concentration_ceiling():
    result = assess(
        policy=make_policy(max_symbol_open_risk_fraction=Decimal("0.015")),
        risk_state=ledger_state(
            open_position_risk=Decimal("150"),
            remaining_open_risk_capacity=Decimal("50"),
            open_risk_by_symbol=(("EURUSD", Decimal("150")),),
            new_trade_risk_budget=Decimal("50"),
        ),
    )
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("NO_REMAINING_RISK_CAPACITY",)



def test_pretrade_assessment_sizes_down_to_remaining_symbol_concentration_headroom():
    selected_policy = make_policy(max_symbol_open_risk_fraction=Decimal("0.015"))
    state = ledger_state(
        open_position_risk=Decimal("100"),
        remaining_open_risk_capacity=Decimal("100"),
        open_risk_by_symbol=(("EURUSD", Decimal("100")),),
        new_trade_risk_budget=Decimal("100"),
    )
    result = assess(policy=selected_policy, risk_state=state)
    assert result.decision.verdict is RiskVerdict.APPROVE
    assert result.approved_volume == Decimal("0.10")
    assert result.estimated_loss_at_stop == Decimal("50.00")



def test_symbol_headroom_cannot_mask_an_invalid_account_wide_trade_budget():
    selected_policy = make_policy(
        max_total_open_risk_fraction=Decimal("0.025"),
        max_symbol_open_risk_fraction=Decimal("0.015"),
    )
    state = ledger_state(
        open_position_risk=Decimal("100"),
        remaining_open_risk_capacity=Decimal("150"),
        open_risk_by_symbol=(("EURUSD", Decimal("100")),),
        new_trade_risk_budget=Decimal("150"),
    )
    result = assess(policy=selected_policy, risk_state=state)
    assert result.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.decision.reason_codes == ("ACCOUNT_RISK_PER_TRADE_BUDGET_MISMATCH",)



def cost_inputs(**overrides):
    values = {
        "symbol": "EURUSD",
        "direction": "BUY",
        "account_currency": "USD",
        "tick_value_currency": "USD",
        "commission_currency": "USD",
        "swap_currency": "USD",
        "entry_price": Decimal("1.1000"),
        "stop_price": Decimal("1.0950"),
        "target_price": Decimal("1.1100"),
        "volume_lots": Decimal("99"),
        "point_size": Decimal("0.00001"),
        "tick_size": Decimal("0.00001"),
        "tick_value_loss_per_lot": Decimal("1"),
        "spread_points": 10,
        "max_spread_points": 30,
        "commission_per_lot_round_turn": Decimal("7"),
        "slippage_points_per_side": Decimal("2"),
        "swap_cost_total": Decimal("0"),
        "estimated_latency_ms": 80,
        "max_latency_ms": 150,
        "quote_age_ms": 100,
        "max_quote_age_ms": 500,
        "session_allowed": True,
        "news_blackout_active": False,
        "minimum_net_reward_to_risk": Decimal("1.5"),
    }
    values.update(overrides)
    return TradeCostInputs(**values)


def test_cost_aware_assessment_prices_the_exact_risk_approved_volume():
    account, quote, spec, proposal = inputs()
    result = assess_trade_with_cost_gate(
        make_policy(), account, quote, spec, ledger_state(), proposal,
        cost_inputs(),
        NOW,
        margin_calculator=lambda *_: Decimal("220"),
    )
    assert result.risk_assessment.decision.verdict is RiskVerdict.APPROVE
    assert result.risk_assessment.approved_volume == Decimal("0.20")
    assert result.cost_report is not None
    assert result.cost_report.status is CostGateStatus.APPROVED
    assert result.cost_report.total_cost == Decimal("4.20")


def test_cost_aware_assessment_holds_when_execution_cost_evidence_is_missing():
    account, quote, spec, proposal = inputs()
    result = assess_trade_with_cost_gate(
        make_policy(), account, quote, spec, ledger_state(), proposal,
        cost_inputs(commission_per_lot_round_turn=None),
        NOW,
        margin_calculator=lambda *_: Decimal("220"),
    )
    assert result.risk_assessment.decision.verdict is RiskVerdict.SAFE_HOLD
    assert result.risk_assessment.approved_volume == Decimal("0")
    assert result.cost_report is not None
    assert result.cost_report.status is CostGateStatus.REJECTED
    assert "MISSING_COST_OR_EXECUTION_INPUT:commission_per_lot_round_turn" in (
        result.risk_assessment.decision.reason_codes
    )


def test_cost_aware_assessment_rejects_cost_inputs_for_another_proposal():
    account, quote, spec, proposal = inputs()
    result = assess_trade_with_cost_gate(
        make_policy(), account, quote, spec, ledger_state(), proposal,
        cost_inputs(symbol="GBPUSD"),
        NOW,
        margin_calculator=lambda *_: Decimal("220"),
    )
    assert result.risk_assessment.decision.verdict is RiskVerdict.REJECT
    assert result.risk_assessment.decision.reason_codes == (
        "COST_INPUT_PROPOSAL_MISMATCH",
    )
    assert result.cost_report is None
