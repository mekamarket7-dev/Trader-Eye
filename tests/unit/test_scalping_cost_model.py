from decimal import Decimal

from trader_eye_risk.cost_model import (
    CostGateStatus,
    TradeCostInputs,
    evaluate_trade_costs,
)


def inputs(**overrides):
    values = {
        "symbol": "EURUSD",
        "direction": "BUY",
        "account_currency": "USD",
        "tick_value_currency": "USD",
        "commission_currency": "USD",
        "swap_currency": "USD",
        "entry_price": Decimal("1.10000"),
        "stop_price": Decimal("1.09500"),
        "target_price": Decimal("1.11000"),
        "volume_lots": Decimal("0.10"),
        "point_size": Decimal("0.00001"),
        "tick_size": Decimal("0.00001"),
        "tick_value_loss_per_lot": Decimal("1"),
        "spread_points": 10,
        "max_spread_points": 20,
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


def test_scalping_cost_gate_computes_all_costs_and_net_reward_to_risk():
    report = evaluate_trade_costs(inputs())
    assert report.status is CostGateStatus.APPROVED
    assert report.spread_cost == Decimal("1.00")
    assert report.commission_cost == Decimal("0.70")
    assert report.slippage_cost == Decimal("0.40")
    assert report.total_cost == Decimal("2.10")
    assert report.net_reward is not None and report.net_reward > 0
    assert report.net_reward_to_risk is not None
    assert report.decision_role == "PRE_TRADE_COST_GATE_ONLY"


def test_scalping_cost_gate_rejects_unknown_costs_and_execution_inputs():
    report = evaluate_trade_costs(inputs(
        commission_per_lot_round_turn=None,
        slippage_points_per_side=None,
        news_blackout_active=None,
    ))
    assert report.status is CostGateStatus.REJECTED
    assert "MISSING_COST_OR_EXECUTION_INPUT:commission_per_lot_round_turn" in report.reason_codes
    assert "MISSING_COST_OR_EXECUTION_INPUT:slippage_points_per_side" in report.reason_codes
    assert "MISSING_COST_OR_EXECUTION_INPUT:news_blackout_active" in report.reason_codes


def test_scalping_cost_gate_rejects_spread_latency_news_and_bad_geometry():
    assert "SPREAD_ABOVE_POLICY_LIMIT" in evaluate_trade_costs(
        inputs(spread_points=30)
    ).reason_codes
    assert "EXECUTION_LATENCY_ABOVE_POLICY_LIMIT" in evaluate_trade_costs(
        inputs(estimated_latency_ms=200)
    ).reason_codes
    assert "HIGH_IMPACT_NEWS_BLACKOUT" in evaluate_trade_costs(
        inputs(news_blackout_active=True)
    ).reason_codes
    assert "BUY_STOP_TARGET_GEOMETRY_INVALID" in evaluate_trade_costs(
        inputs(stop_price=Decimal("1.10500"))
    ).reason_codes



def test_scalping_cost_gate_rejects_malformed_decimal_inputs_without_crashing():
    malformed = evaluate_trade_costs(inputs(tick_value_loss_per_lot=1))
    assert malformed.status is CostGateStatus.REJECTED
    assert "INVALID_DECIMAL_INPUT:tick_value_loss_per_lot" in malformed.reason_codes

    non_finite = evaluate_trade_costs(
        inputs(commission_per_lot_round_turn=Decimal("NaN"))
    )
    assert non_finite.status is CostGateStatus.REJECTED
    assert "NON_FINITE_INPUT:commission_per_lot_round_turn" in non_finite.reason_codes


def test_scalping_cost_gate_rejects_unknown_or_malformed_currency_identity():
    unknown = evaluate_trade_costs(inputs(commission_currency=None))
    assert unknown.status is CostGateStatus.REJECTED
    assert "MISSING_COST_OR_EXECUTION_INPUT:commission_currency" in unknown.reason_codes

    malformed = evaluate_trade_costs(inputs(swap_currency=123))
    assert malformed.status is CostGateStatus.REJECTED
    assert "INVALID_IDENTITY_INPUT:swap_currency" in malformed.reason_codes
