from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_domain.models import AccountSnapshot, QuoteSnapshot, SymbolSpec
from trader_eye_risk.assessment import TradeProposal, assess_trade
from trader_eye_risk.policy import RiskPolicy
from trader_eye_risk.decision import RiskVerdict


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
        "max_open_positions": 3, "kill_switch": False,
    }
    values.update(overrides)
    return RiskPolicy(**values)


def inputs():
    account = AccountSnapshot(
        login=123456, server="Demo-Server", currency="USD",
        balance=Decimal("10000"), equity=Decimal("10000"),
        margin=Decimal("0"), margin_free=Decimal("10000"), leverage=100,
        captured_at_utc=NOW,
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
        stop_loss=Decimal("1.0950"), margin_required_per_lot=Decimal("1100"),
        observed_at_utc=NOW, open_positions=0,
        daily_loss_fraction=Decimal("0"), current_drawdown_fraction=Decimal("0"),
    )
    return account, quote, spec, proposal


def test_risk_engine_calculates_step_aligned_volume_within_budget():
    account, quote, spec, proposal = inputs()
    result = assess_trade(make_policy(), account, quote, spec, proposal, NOW)
    assert result.decision.verdict is RiskVerdict.APPROVE
    assert result.approved_volume == Decimal("0.20")
    assert result.estimated_loss_at_stop <= Decimal("100")


def test_kill_switch_fails_closed():
    account, quote, spec, proposal = inputs()
    result = assess_trade(make_policy(kill_switch=True), account, quote, spec, proposal, NOW)
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("KILL_SWITCH_ACTIVE",)


def test_account_binding_mismatch_fails_closed():
    account, quote, spec, proposal = inputs()
    result = assess_trade(make_policy(account_login=999), account, quote, spec, proposal, NOW)
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("ACCOUNT_POLICY_MISMATCH",)


def test_stale_market_data_fails_closed():
    account, quote, spec, proposal = inputs()
    stale = QuoteSnapshot(
        symbol=quote.symbol, bid=quote.bid, ask=quote.ask, time_msc=quote.time_msc,
        captured_at_utc=NOW - timedelta(seconds=6),
    )
    result = assess_trade(make_policy(), account, stale, spec, proposal, NOW)
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("MARKET_DATA_STALE_OR_FUTURE",)


def test_spread_limit_fails_closed():
    account, quote, spec, proposal = inputs()
    wide = QuoteSnapshot(
        symbol="EURUSD", bid=Decimal("1.0990"), ask=Decimal("1.1000"),
        time_msc=quote.time_msc, captured_at_utc=NOW,
    )
    result = assess_trade(make_policy(), account, wide, spec, proposal, NOW)
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("SPREAD_LIMIT",)


def test_non_finite_or_out_of_range_daily_loss_is_rejected_at_proposal_boundary():
    import pytest
    with pytest.raises(ValueError, match="daily_loss_fraction"):
        TradeProposal(
            symbol="EURUSD", side="BUY", entry_price=Decimal("1.1"),
            stop_loss=Decimal("1.09"), margin_required_per_lot=Decimal("100"),
            observed_at_utc=NOW, open_positions=0,
            daily_loss_fraction=Decimal("NaN"), current_drawdown_fraction=Decimal("0"),
        )


def test_stale_account_snapshot_fails_closed():
    account, quote, spec, proposal = inputs()
    from dataclasses import replace
    stale_account = replace(account, captured_at_utc=NOW - timedelta(minutes=1))
    result = assess_trade(make_policy(), stale_account, quote, spec, proposal, NOW)
    assert result.decision.verdict is RiskVerdict.REJECT
    assert result.decision.reason_codes == ("ACCOUNT_OR_SYMBOL_SPEC_STALE",)
