"""Deterministic account-level risk calculations; no broker or network side effects."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Mapping

from trader_eye_domain.models import (
    AccountSnapshot,
    OrderSnapshot,
    PositionSnapshot,
    QuoteSnapshot,
    SymbolSpec,
)

from .policy import RiskPolicy


class DealCategory(StrEnum):
    TRADING = "TRADING"
    NON_TRADING_COST = "NON_TRADING_COST"
    CASH_FLOW = "CASH_FLOW"
    OTHER = "OTHER"


@dataclass(frozen=True, slots=True)
class RiskLedgerDeal:
    idempotency_key: str
    occurred_at_utc: datetime
    amount: Decimal
    currency: str
    category: DealCategory

    def __post_init__(self) -> None:
        if (
            not isinstance(self.idempotency_key, str)
            or not self.idempotency_key.strip()
            or len(self.idempotency_key) > 200
        ):
            raise ValueError("idempotency_key must contain 1..200 characters")
        _require_utc(self.occurred_at_utc, "occurred_at_utc")
        if not isinstance(self.amount, Decimal) or not self.amount.is_finite():
            raise ValueError("deal amount must be a finite Decimal")
        if not isinstance(self.currency, str) or not self.currency.strip():
            raise ValueError("deal currency must be a non-empty string")
        if not isinstance(self.category, DealCategory):
            raise ValueError("deal category must be a recognized DealCategory")


class RiskLedgerStatus(StrEnum):
    READY = "READY"
    SAFE_HOLD = "SAFE_HOLD"


@dataclass(frozen=True, slots=True)
class AccountRiskState:
    status: RiskLedgerStatus
    policy_id: str
    policy_version: int
    reason_codes: tuple[str, ...]
    account_currency: str
    equity: Decimal
    margin_utilization_fraction: Decimal
    daily_net_pnl: Decimal | None
    daily_loss_amount: Decimal | None
    daily_loss_fraction: Decimal | None
    drawdown_amount: Decimal | None
    drawdown_fraction: Decimal | None
    open_position_risk: Decimal | None
    remaining_daily_risk_capacity: Decimal | None
    new_trade_risk_budget: Decimal
    open_positions: int
    calculated_at_utc: datetime
    remaining_drawdown_capacity: Decimal | None = None
    remaining_open_risk_capacity: Decimal | None = None
    open_risk_by_symbol: tuple[tuple[str, Decimal], ...] | None = None


def _require_utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


def _safe_hold(
    account: AccountSnapshot,
    now: datetime,
    reasons: list[str],
    positions_count: int,
    policy: RiskPolicy,
) -> AccountRiskState:
    zero = Decimal("0")
    margin_utilization = (
        account.margin / account.equity if account.equity > 0 else Decimal("1")
    )
    return AccountRiskState(
        status=RiskLedgerStatus.SAFE_HOLD,
        policy_id=policy.policy_id,
        policy_version=policy.version,
        reason_codes=tuple(dict.fromkeys(reasons)),
        account_currency=account.currency,
        equity=account.equity,
        margin_utilization_fraction=margin_utilization,
        daily_net_pnl=None,
        daily_loss_amount=None,
        daily_loss_fraction=None,
        drawdown_amount=None,
        drawdown_fraction=None,
        open_position_risk=None,
        remaining_daily_risk_capacity=None,
        new_trade_risk_budget=zero,
        open_positions=positions_count,
        calculated_at_utc=now,
        remaining_drawdown_capacity=None,
        remaining_open_risk_capacity=None,
        open_risk_by_symbol=None,
    )


def safe_hold_account_risk_state(
    *,
    policy: RiskPolicy,
    account: AccountSnapshot,
    reason_codes: tuple[str, ...],
    positions_count: int = 0,
    now_utc: datetime | None = None,
) -> AccountRiskState:
    """Create a policy-bound SAFE_HOLD state when prerequisite evidence is absent."""
    now = now_utc or datetime.now(timezone.utc)
    _require_utc(now, "now_utc")
    if not reason_codes or any(not item.strip() for item in reason_codes):
        raise ValueError("SAFE_HOLD requires non-empty reason codes")
    if positions_count < 0:
        raise ValueError("positions_count cannot be negative")
    return _safe_hold(account, now, list(reason_codes), positions_count, policy)


def calculate_account_risk_state(
    *,
    policy: RiskPolicy,
    account: AccountSnapshot,
    positions: tuple[PositionSnapshot, ...],
    symbol_specs: Mapping[str, SymbolSpec],
    pending_orders: tuple[OrderSnapshot, ...] = (),
    quotes: Mapping[str, QuoteSnapshot],
    deals: tuple[RiskLedgerDeal, ...],
    day_start_utc: datetime,
    day_open_equity: Decimal,
    cashflow_adjusted_high_watermark_equity: Decimal,
    history_complete: bool,
    positions_complete: bool,
    positions_observed_at_utc: datetime | None = None,
    now_utc: datetime | None = None,
    max_account_snapshot_age_seconds: int = 30,
    max_positions_snapshot_age_seconds: int = 30,
    max_symbol_spec_age_seconds: int = 300,
    max_quote_age_seconds: int = 5,
    high_watermark_valid: bool = False,
) -> AccountRiskState:
    """Calculate account risk capacity; incomplete or stale evidence fails closed.

    Cash-flow deals are removed from equity change before calculating trading
    PnL. Open-position risk is marked from the executable liquidation side of
    the latest quote (Bid for BUY, Ask for SELL) to the protective stop.
    MT5 tick_value is assumed to be denominated in the account deposit currency;
    the broker's symbol metadata must confirm that assumption before use.
    """
    now = now_utc or datetime.now(timezone.utc)
    positions_observed = positions_observed_at_utc or account.captured_at_utc
    _require_utc(now, "now_utc")
    _require_utc(day_start_utc, "day_start_utc")
    _require_utc(positions_observed, "positions_observed_at_utc")
    if day_start_utc.date() != now.date() or day_start_utc > now:
        raise ValueError(
            "day_start_utc must be a UTC anchor no later than now on the current UTC date"
        )
    if type(history_complete) is not bool or type(positions_complete) is not bool:
        raise ValueError("history_complete and positions_complete must be booleans")
    if type(high_watermark_valid) is not bool:
        raise ValueError("high_watermark_valid must be a boolean")
    if not isinstance(day_open_equity, Decimal) or not day_open_equity.is_finite() or day_open_equity <= 0:
        raise ValueError("day_open_equity must be a finite positive Decimal")
    if (
        not isinstance(cashflow_adjusted_high_watermark_equity, Decimal)
        or not cashflow_adjusted_high_watermark_equity.is_finite()
        or cashflow_adjusted_high_watermark_equity <= 0
    ):
        raise ValueError("cashflow-adjusted high-water mark must be a finite positive Decimal")
    if (
        not cashflow_adjusted_high_watermark_equity.is_finite()
        or cashflow_adjusted_high_watermark_equity <= 0
    ):
        raise ValueError("cashflow-adjusted high-water mark must be finite and positive")
    age_limits = (
        max_account_snapshot_age_seconds,
        max_positions_snapshot_age_seconds,
        max_symbol_spec_age_seconds,
        max_quote_age_seconds,
    )
    if any(type(limit) is not int or limit <= 0 for limit in age_limits):
        raise ValueError("all evidence age limits must be positive integers")

    reasons: list[str] = []
    if account.login != policy.account_login or account.server != policy.broker_server:
        reasons.append("ACCOUNT_POLICY_MISMATCH")
    if not policy.issued_at_utc <= now < policy.expires_at_utc:
        reasons.append("POLICY_NOT_CURRENT")
    if policy.kill_switch:
        reasons.append("KILL_SWITCH_ACTIVE")
    if account.equity <= 0:
        reasons.append("ACCOUNT_EQUITY_UNAVAILABLE")
    account_age = (now - account.captured_at_utc).total_seconds()
    if account_age < 0 or account_age > max_account_snapshot_age_seconds:
        reasons.append("ACCOUNT_SNAPSHOT_STALE_OR_FUTURE")
    positions_age = (now - positions_observed).total_seconds()
    if positions_age < 0 or positions_age > max_positions_snapshot_age_seconds:
        reasons.append("POSITIONS_SNAPSHOT_STALE_OR_FUTURE")
    if not history_complete:
        reasons.append("BROKER_HISTORY_INCOMPLETE")
    if not positions_complete:
        reasons.append("BROKER_POSITIONS_INCOMPLETE")
    if not high_watermark_valid:
        reasons.append("HIGH_WATERMARK_CONTINUITY_LOST")
    if cashflow_adjusted_high_watermark_equity < day_open_equity:
        reasons.append("HIGH_WATERMARK_BELOW_DAY_OPEN_EQUITY")
    if len({position.ticket for position in positions}) != len(positions):
        reasons.append("DUPLICATE_OPEN_POSITION_TICKET")
    if pending_orders:
        # Until pending-order stop risk is valued and reserved, any active pending
        # order could fill outside the live-position risk budget.
        reasons.append("PENDING_ORDERS_RISK_UNQUALIFIED")
    if len(positions) >= policy.max_open_positions:
        reasons.append("MAX_OPEN_POSITIONS")

    margin_utilization = (
        account.margin / account.equity if account.equity > 0 else Decimal("1")
    )
    if margin_utilization >= policy.max_margin_utilization_fraction:
        reasons.append("MARGIN_UTILIZATION_LIMIT")

    seen_keys: set[str] = set()
    cash_flows = Decimal("0")
    for deal in deals:
        if deal.idempotency_key in seen_keys:
            reasons.append("DUPLICATE_LEDGER_DEAL")
            continue
        seen_keys.add(deal.idempotency_key)
        if deal.currency.upper() != account.currency.upper():
            reasons.append("DEAL_CURRENCY_MISMATCH")
        if deal.occurred_at_utc > now:
            reasons.append("FUTURE_BROKER_DEAL")
        if deal.category is DealCategory.CASH_FLOW and day_start_utc <= deal.occurred_at_utc <= now:
            cash_flows += deal.amount
        elif deal.category is DealCategory.OTHER and deal.amount != 0:
            reasons.append("UNCLASSIFIED_BROKER_DEAL")

    open_risk = Decimal("0")
    open_risk_by_symbol: dict[str, Decimal] = {}
    for position in positions:
        spec = symbol_specs.get(position.symbol)
        quote = quotes.get(position.symbol)
        if position.stop_loss <= 0:
            reasons.append("UNPROTECTED_OPEN_POSITION")
            continue
        if spec is None or spec.symbol != position.symbol:
            reasons.append("OPEN_POSITION_SYMBOL_SPEC_MISSING")
            continue
        spec_age = (now - spec.captured_at_utc).total_seconds()
        if spec_age < 0 or spec_age > max_symbol_spec_age_seconds:
            reasons.append("OPEN_POSITION_SYMBOL_SPEC_STALE_OR_FUTURE")
            continue
        if spec.tick_size <= 0 or spec.tick_value <= 0:
            reasons.append("OPEN_POSITION_TICK_VALUE_UNAVAILABLE")
            continue
        if quote is None or quote.symbol != position.symbol:
            reasons.append("OPEN_POSITION_QUOTE_MISSING")
            continue
        quote_age = (now - quote.captured_at_utc).total_seconds()
        if quote_age < 0 or quote_age > max_quote_age_seconds:
            reasons.append("OPEN_POSITION_QUOTE_STALE_OR_FUTURE")
            continue
        liquidation_price = quote.bid if position.side == "BUY" else quote.ask
        if position.side == "BUY" and position.stop_loss >= liquidation_price:
            reasons.append("OPEN_POSITION_STOP_BREACHED_OR_INVALID")
            continue
        if position.side == "SELL" and position.stop_loss <= liquidation_price:
            reasons.append("OPEN_POSITION_STOP_BREACHED_OR_INVALID")
            continue
        distance_ticks = abs(liquidation_price - position.stop_loss) / spec.tick_size
        position_risk = distance_ticks * spec.tick_value * position.volume
        open_risk += position_risk
        open_risk_by_symbol[position.symbol] = (
            open_risk_by_symbol.get(position.symbol, Decimal("0")) + position_risk
        )

    symbol_open_risk_limit = account.equity * policy.max_symbol_open_risk_fraction
    if any(value > symbol_open_risk_limit for value in open_risk_by_symbol.values()):
        reasons.append("MAX_SYMBOL_OPEN_RISK_EXCEEDED")

    if reasons:
        return _safe_hold(account, now, reasons, len(positions), policy)

    daily_net_pnl = account.equity - day_open_equity - cash_flows
    daily_loss_amount = max(Decimal("0"), -daily_net_pnl)
    daily_loss_fraction = daily_loss_amount / day_open_equity
    high_watermark = max(cashflow_adjusted_high_watermark_equity, account.equity)
    drawdown_amount = max(Decimal("0"), high_watermark - account.equity)
    drawdown_fraction = drawdown_amount / high_watermark

    daily_loss_limit = day_open_equity * policy.max_daily_loss_fraction
    remaining_capacity = max(
        Decimal("0"), daily_loss_limit - daily_loss_amount - open_risk
    )
    remaining_drawdown_capacity = max(
        Decimal("0"),
        high_watermark * policy.max_drawdown_fraction - drawdown_amount - open_risk,
    )
    total_open_risk_limit = account.equity * policy.max_total_open_risk_fraction
    remaining_open_risk_capacity = max(
        Decimal("0"), total_open_risk_limit - open_risk
    )
    per_trade_budget = account.equity * policy.risk_per_trade_fraction
    new_trade_budget = min(
        per_trade_budget, remaining_capacity, remaining_drawdown_capacity,
        remaining_open_risk_capacity,
    )
    if daily_loss_fraction >= policy.max_daily_loss_fraction:
        reasons.append("DAILY_LOSS_LIMIT")
    if drawdown_fraction >= policy.max_drawdown_fraction:
        reasons.append("DRAWDOWN_LIMIT")
    if remaining_capacity <= 0:
        reasons.append("DAILY_RISK_CAPACITY_EXHAUSTED")
    if remaining_drawdown_capacity <= 0:
        reasons.append("DRAWDOWN_RISK_CAPACITY_EXHAUSTED")
    if open_risk > total_open_risk_limit:
        reasons.append("MAX_TOTAL_OPEN_RISK_EXCEEDED")
    if remaining_open_risk_capacity <= 0:
        reasons.append("OPEN_RISK_CAPACITY_EXHAUSTED")
    if new_trade_budget <= 0 and not reasons:
        reasons.append("RISK_CAPACITY_EXHAUSTED")

    status = RiskLedgerStatus.SAFE_HOLD if reasons else RiskLedgerStatus.READY
    return AccountRiskState(
        status=status,
        policy_id=policy.policy_id,
        policy_version=policy.version,
        reason_codes=tuple(reasons),
        account_currency=account.currency,
        equity=account.equity,
        margin_utilization_fraction=margin_utilization,
        daily_net_pnl=daily_net_pnl,
        daily_loss_amount=daily_loss_amount,
        daily_loss_fraction=daily_loss_fraction,
        drawdown_amount=drawdown_amount,
        drawdown_fraction=drawdown_fraction,
        open_position_risk=open_risk,
        remaining_daily_risk_capacity=remaining_capacity,
        new_trade_risk_budget=Decimal("0") if reasons else new_trade_budget,
        open_positions=len(positions),
        calculated_at_utc=now,
        remaining_drawdown_capacity=remaining_drawdown_capacity,
        remaining_open_risk_capacity=remaining_open_risk_capacity,
        open_risk_by_symbol=tuple(sorted(open_risk_by_symbol.items())),
    )
