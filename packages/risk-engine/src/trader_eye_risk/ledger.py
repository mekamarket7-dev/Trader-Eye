"""Deterministic account-level risk ledger calculations.

Consumes normalized, account-scoped broker evidence. Performs no I/O and never
infers missing data or authorizes broker execution.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Mapping

from trader_eye_domain.models import AccountSnapshot, PositionSnapshot, SymbolSpec

from .policy import RiskPolicy


class DealCategory(StrEnum):
    """Normalized broker-deal classification for cash-flow adjustment."""

    TRADING = "TRADING"
    NON_TRADING_COST = "NON_TRADING_COST"
    CASH_FLOW = "CASH_FLOW"
    OTHER = "OTHER"


@dataclass(frozen=True, slots=True)
class RiskLedgerDeal:
    """One immutable broker deal normalized to the account deposit currency."""

    idempotency_key: str
    occurred_at_utc: datetime
    amount: Decimal
    currency: str
    category: DealCategory

    def __post_init__(self) -> None:
        if not self.idempotency_key.strip() or len(self.idempotency_key) > 200:
            raise ValueError("idempotency_key must contain 1..200 characters")
        _require_utc(self.occurred_at_utc, "occurred_at_utc")
        if not self.amount.is_finite():
            raise ValueError("deal amount must be finite")
        if not self.currency.strip():
            raise ValueError("deal currency is required")


class RiskLedgerStatus(StrEnum):
    READY = "READY"
    SAFE_HOLD = "SAFE_HOLD"


@dataclass(frozen=True, slots=True)
class AccountRiskState:
    status: RiskLedgerStatus
    reason_codes: tuple[str, ...]
    account_currency: str
    equity: Decimal
    daily_net_pnl: Decimal
    daily_loss_amount: Decimal
    daily_loss_fraction: Decimal
    drawdown_amount: Decimal
    drawdown_fraction: Decimal
    open_position_risk: Decimal
    remaining_daily_risk_capacity: Decimal
    new_trade_risk_budget: Decimal
    open_positions: int
    calculated_at_utc: datetime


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
) -> AccountRiskState:
    zero = Decimal("0")
    return AccountRiskState(
        status=RiskLedgerStatus.SAFE_HOLD,
        reason_codes=tuple(dict.fromkeys(reasons)),
        account_currency=account.currency,
        equity=account.equity,
        daily_net_pnl=zero,
        daily_loss_amount=zero,
        daily_loss_fraction=zero,
        drawdown_amount=zero,
        drawdown_fraction=zero,
        open_position_risk=zero,
        remaining_daily_risk_capacity=zero,
        new_trade_risk_budget=zero,
        open_positions=positions_count,
        calculated_at_utc=now,
    )


def calculate_account_risk_state(
    *,
    policy: RiskPolicy,
    account: AccountSnapshot,
    positions: tuple[PositionSnapshot, ...],
    symbol_specs: Mapping[str, SymbolSpec],
    deals: tuple[RiskLedgerDeal, ...],
    day_start_utc: datetime,
    day_open_equity: Decimal,
    cashflow_adjusted_high_watermark_equity: Decimal,
    history_complete: bool,
    positions_complete: bool,
    now_utc: datetime | None = None,
) -> AccountRiskState:
    """Calculate account risk capacity; incomplete evidence fails closed.

    day_open_equity is the verified equity baseline at the configured UTC risk
    day boundary. The high-water mark must be adjusted for external deposits
    and withdrawals. Deal amounts are signed and expressed in deposit currency.
    """
    now = now_utc or datetime.now(timezone.utc)
    _require_utc(now, "now_utc")
    _require_utc(day_start_utc, "day_start_utc")
    if day_start_utc.time() != time(0, 0) or day_start_utc.date() != now.date():
        raise ValueError("day_start_utc must be midnight UTC on the current UTC date")
    if not day_open_equity.is_finite() or day_open_equity <= 0:
        raise ValueError("day_open_equity must be finite and positive")
    if (
        not cashflow_adjusted_high_watermark_equity.is_finite()
        or cashflow_adjusted_high_watermark_equity <= 0
    ):
        raise ValueError("cashflow-adjusted high-water mark must be finite and positive")

    reasons: list[str] = []
    if account.login != policy.account_login or account.server != policy.broker_server:
        reasons.append("ACCOUNT_POLICY_MISMATCH")
    if not policy.issued_at_utc <= now < policy.expires_at_utc:
        reasons.append("POLICY_NOT_CURRENT")
    if policy.kill_switch:
        reasons.append("KILL_SWITCH_ACTIVE")
    if account.equity <= 0:
        reasons.append("ACCOUNT_EQUITY_UNAVAILABLE")
    if not history_complete:
        reasons.append("BROKER_HISTORY_INCOMPLETE")
    if not positions_complete:
        reasons.append("BROKER_POSITIONS_INCOMPLETE")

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
    for position in positions:
        spec = symbol_specs.get(position.symbol)
        if position.stop_loss <= 0:
            reasons.append("UNPROTECTED_OPEN_POSITION")
            continue
        if spec is None or spec.symbol != position.symbol:
            reasons.append("OPEN_POSITION_SYMBOL_SPEC_MISSING")
            continue
        if spec.tick_size <= 0 or spec.tick_value <= 0:
            reasons.append("OPEN_POSITION_TICK_VALUE_UNAVAILABLE")
            continue
        if position.side == "BUY" and position.stop_loss >= position.price_open:
            reasons.append("OPEN_POSITION_STOP_INVALID")
            continue
        if position.side == "SELL" and position.stop_loss <= position.price_open:
            reasons.append("OPEN_POSITION_STOP_INVALID")
            continue
        distance_ticks = abs(position.price_open - position.stop_loss) / spec.tick_size
        open_risk += distance_ticks * spec.tick_value * position.volume

    if reasons:
        return _safe_hold(account, now, reasons, len(positions))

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
    per_trade_budget = account.equity * policy.risk_per_trade_fraction
    new_trade_budget = min(per_trade_budget, remaining_capacity)

    if daily_loss_fraction >= policy.max_daily_loss_fraction:
        reasons.append("DAILY_LOSS_LIMIT")
    if drawdown_fraction >= policy.max_drawdown_fraction:
        reasons.append("DRAWDOWN_LIMIT")
    if new_trade_budget <= 0:
        reasons.append("DAILY_RISK_CAPACITY_EXHAUSTED")

    status = RiskLedgerStatus.SAFE_HOLD if reasons else RiskLedgerStatus.READY
    return AccountRiskState(
        status=status,
        reason_codes=tuple(reasons),
        account_currency=account.currency,
        equity=account.equity,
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
    )
