"""Fail-closed scalping cost and execution-quality gate; never submits orders."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class CostGateStatus(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class TradeCostInputs:
    symbol: str
    direction: str
    account_currency: str
    tick_value_currency: str
    commission_currency: str | None
    swap_currency: str | None
    entry_price: Decimal
    stop_price: Decimal
    target_price: Decimal
    volume_lots: Decimal
    point_size: Decimal
    tick_size: Decimal
    tick_value_loss_per_lot: Decimal
    spread_points: int | None
    max_spread_points: int | None
    commission_per_lot_round_turn: Decimal | None
    slippage_points_per_side: Decimal | None
    swap_cost_total: Decimal | None
    estimated_latency_ms: int | None
    max_latency_ms: int | None
    quote_age_ms: int | None
    max_quote_age_ms: int | None
    session_allowed: bool | None
    news_blackout_active: bool | None
    minimum_net_reward_to_risk: Decimal


@dataclass(frozen=True, slots=True)
class TradeCostReport:
    status: CostGateStatus
    symbol: str
    reason_codes: tuple[str, ...]
    gross_reward: Decimal | None
    gross_stop_risk: Decimal | None
    spread_cost: Decimal | None
    commission_cost: Decimal | None
    slippage_cost: Decimal | None
    swap_cost: Decimal | None
    total_cost: Decimal | None
    net_reward: Decimal | None
    net_risk: Decimal | None
    net_reward_to_risk: Decimal | None
    decision_role: str
    limitations: tuple[str, ...]


def evaluate_trade_costs(inputs: TradeCostInputs) -> TradeCostReport:
    reasons: list[str] = []
    for name, value in (
        ("symbol", inputs.symbol),
        ("direction", inputs.direction),
        ("account_currency", inputs.account_currency),
        ("tick_value_currency", inputs.tick_value_currency),
        ("commission_currency", inputs.commission_currency),
        ("swap_currency", inputs.swap_currency),
    ):
        if not isinstance(value, str) or not value.strip():
            reasons.append(f"INVALID_IDENTITY_INPUT:{name}")
    required = (
        ("spread_points", inputs.spread_points),
        ("max_spread_points", inputs.max_spread_points),
        ("commission_per_lot_round_turn", inputs.commission_per_lot_round_turn),
        ("slippage_points_per_side", inputs.slippage_points_per_side),
        ("swap_cost_total", inputs.swap_cost_total),
        ("estimated_latency_ms", inputs.estimated_latency_ms),
        ("max_latency_ms", inputs.max_latency_ms),
        ("quote_age_ms", inputs.quote_age_ms),
        ("max_quote_age_ms", inputs.max_quote_age_ms),
        ("session_allowed", inputs.session_allowed),
        ("news_blackout_active", inputs.news_blackout_active),
        ("commission_currency", inputs.commission_currency),
        ("swap_currency", inputs.swap_currency),
    )
    reasons.extend(
        f"MISSING_COST_OR_EXECUTION_INPUT:{required_name}"
        for required_name, required_value in required
        if required_value is None
    )
    if reasons:
        return _rejected(inputs, tuple(reasons))
    assert inputs.commission_per_lot_round_turn is not None
    assert inputs.slippage_points_per_side is not None
    assert inputs.swap_cost_total is not None
    if not inputs.symbol.strip() or inputs.direction not in {"BUY", "SELL"}:
        reasons.append("INVALID_SYMBOL_OR_DIRECTION")
    if not inputs.account_currency.strip() or (
        inputs.tick_value_currency.upper() != inputs.account_currency.upper()
    ):
        reasons.append("TICK_VALUE_CURRENCY_MISMATCH")
    if inputs.commission_currency is not None and (
        inputs.commission_currency.upper() != inputs.account_currency.upper()
    ):
        reasons.append("COMMISSION_CURRENCY_MISMATCH")
    if inputs.swap_currency is not None and (
        inputs.swap_currency.upper() != inputs.account_currency.upper()
    ):
        reasons.append("SWAP_CURRENCY_MISMATCH")

    decimal_fields = (
        ("entry_price", inputs.entry_price),
        ("stop_price", inputs.stop_price),
        ("target_price", inputs.target_price),
        ("volume_lots", inputs.volume_lots),
        ("point_size", inputs.point_size),
        ("tick_size", inputs.tick_size),
        ("tick_value_loss_per_lot", inputs.tick_value_loss_per_lot),
        ("commission_per_lot_round_turn", inputs.commission_per_lot_round_turn),
        ("slippage_points_per_side", inputs.slippage_points_per_side),
        ("swap_cost_total", inputs.swap_cost_total),
        ("minimum_net_reward_to_risk", inputs.minimum_net_reward_to_risk),
    )
    for decimal_name, decimal_value in decimal_fields:
        if not isinstance(decimal_value, Decimal):
            reasons.append(f"INVALID_DECIMAL_INPUT:{decimal_name}")
        elif not decimal_value.is_finite():
            reasons.append(f"NON_FINITE_INPUT:{decimal_name}")
    if reasons:
        return _rejected(inputs, tuple(dict.fromkeys(reasons)))
    for price_name, price_value in (
        ("entry_price", inputs.entry_price),
        ("stop_price", inputs.stop_price),
        ("target_price", inputs.target_price),
    ):
        if price_value.is_finite() and price_value <= 0:
            reasons.append(f"NON_POSITIVE_INPUT:{price_name}")
    for positive_name, positive_value in (
        ("volume_lots", inputs.volume_lots),
        ("point_size", inputs.point_size),
        ("tick_size", inputs.tick_size),
        ("tick_value_loss_per_lot", inputs.tick_value_loss_per_lot),
        ("minimum_net_reward_to_risk", inputs.minimum_net_reward_to_risk),
    ):
        if positive_value.is_finite() and positive_value <= 0:
            reasons.append(f"NON_POSITIVE_INPUT:{positive_name}")
    for cost_name, cost_value in (
        ("commission_per_lot_round_turn", inputs.commission_per_lot_round_turn),
        ("slippage_points_per_side", inputs.slippage_points_per_side),
        ("swap_cost_total", inputs.swap_cost_total),
    ):
        if cost_value is not None and cost_value.is_finite() and cost_value < 0:
            reasons.append(f"NEGATIVE_COST_INPUT:{cost_name}")
    if type(inputs.spread_points) is not int or type(inputs.max_spread_points) is not int:
        reasons.append("SPREAD_POINTS_MUST_BE_INTEGERS")
    elif inputs.spread_points < 0 or inputs.max_spread_points < 0:
        reasons.append("SPREAD_POINTS_MUST_BE_NON_NEGATIVE")
    elif inputs.spread_points > inputs.max_spread_points:
        reasons.append("SPREAD_ABOVE_POLICY_LIMIT")
    for name, metric_value in (
        ("estimated_latency_ms", inputs.estimated_latency_ms),
        ("max_latency_ms", inputs.max_latency_ms),
        ("quote_age_ms", inputs.quote_age_ms),
        ("max_quote_age_ms", inputs.max_quote_age_ms),
    ):
        if type(metric_value) is not int or metric_value < 0:
            reasons.append(f"INVALID_EXECUTION_METRIC:{name}")
    if (
        type(inputs.estimated_latency_ms) is int
        and type(inputs.max_latency_ms) is int
        and inputs.estimated_latency_ms > inputs.max_latency_ms
    ):
        reasons.append("EXECUTION_LATENCY_ABOVE_POLICY_LIMIT")
    if (
        type(inputs.quote_age_ms) is int
        and type(inputs.max_quote_age_ms) is int
        and inputs.quote_age_ms > inputs.max_quote_age_ms
    ):
        reasons.append("QUOTE_STALE")
    if inputs.session_allowed is False:
        reasons.append("OUTSIDE_ALLOWED_TRADING_SESSION")
    if inputs.news_blackout_active is True:
        reasons.append("HIGH_IMPACT_NEWS_BLACKOUT")
    if type(inputs.session_allowed) is not bool:
        reasons.append("SESSION_STATUS_UNKNOWN")
    if type(inputs.news_blackout_active) is not bool:
        reasons.append("NEWS_RISK_UNKNOWN")
    if inputs.direction == "BUY" and not (
        inputs.stop_price < inputs.entry_price < inputs.target_price
    ):
        reasons.append("BUY_STOP_TARGET_GEOMETRY_INVALID")
    if inputs.direction == "SELL" and not (
        inputs.target_price < inputs.entry_price < inputs.stop_price
    ):
        reasons.append("SELL_STOP_TARGET_GEOMETRY_INVALID")
    if reasons:
        return _rejected(inputs, tuple(dict.fromkeys(reasons)))

    value_per_point = (
        inputs.tick_value_loss_per_lot * inputs.point_size / inputs.tick_size
    )
    spread_cost = value_per_point * Decimal(inputs.spread_points or 0) * inputs.volume_lots
    slippage_cost = (
        value_per_point
        * (inputs.slippage_points_per_side or Decimal("0"))
        * Decimal("2")
        * inputs.volume_lots
    )
    commission_cost = (inputs.commission_per_lot_round_turn or Decimal("0")) * inputs.volume_lots
    swap_cost = inputs.swap_cost_total or Decimal("0")
    total_cost = spread_cost + slippage_cost + commission_cost + swap_cost
    gross_stop_risk = (
        abs(inputs.entry_price - inputs.stop_price)
        / inputs.tick_size
        * inputs.tick_value_loss_per_lot
        * inputs.volume_lots
    )
    gross_reward = (
        abs(inputs.target_price - inputs.entry_price)
        / inputs.tick_size
        * inputs.tick_value_loss_per_lot
        * inputs.volume_lots
    )
    net_reward = gross_reward - total_cost
    net_risk = gross_stop_risk + total_cost
    net_ratio = net_reward / net_risk if net_risk > 0 else None
    if net_reward <= 0:
        reasons.append("COSTS_EXCEED_EXPECTED_GROSS_REWARD")
    if net_ratio is None or net_ratio < inputs.minimum_net_reward_to_risk:
        reasons.append("NET_REWARD_TO_RISK_BELOW_POLICY")
    return TradeCostReport(
        CostGateStatus.REJECTED if reasons else CostGateStatus.APPROVED,
        inputs.symbol,
        tuple(reasons),
        gross_reward,
        gross_stop_risk,
        spread_cost,
        commission_cost,
        slippage_cost,
        swap_cost,
        total_cost,
        net_reward,
        net_risk,
        net_ratio,
        "PRE_TRADE_COST_GATE_ONLY",
        (
            "COSTS_ARE_ESTIMATES_AND_REQUIRE_BROKER_CALIBRATION",
            "NO_CURRENCY_CONVERSION_IS_PERFORMED",
            "THIS_MODULE_DOES_NOT_SUBMIT_OR_MODIFY_ORDERS",
        ),
    )


def _rejected(inputs: TradeCostInputs, reasons: tuple[str, ...]) -> TradeCostReport:
    return TradeCostReport(
        CostGateStatus.REJECTED,
        inputs.symbol,
        reasons,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        "PRE_TRADE_COST_GATE_ONLY",
        ("MISSING_OR_INVALID_INPUTS_FAIL_CLOSED", "THIS_MODULE_DOES_NOT_SUBMIT_OR_MODIFY_ORDERS"),
    )
