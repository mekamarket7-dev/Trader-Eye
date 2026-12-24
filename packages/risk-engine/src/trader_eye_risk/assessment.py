"""Deterministic, fail-closed pre-trade risk assessment."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN

from trader_eye_domain.models import AccountSnapshot, QuoteSnapshot, SymbolSpec

from .decision import RiskDecision, RiskVerdict
from .policy import RiskPolicy


@dataclass(frozen=True, slots=True)
class TradeProposal:
    symbol: str
    side: str
    entry_price: Decimal
    stop_loss: Decimal
    margin_required_per_lot: Decimal
    observed_at_utc: datetime
    open_positions: int
    daily_loss_fraction: Decimal
    current_drawdown_fraction: Decimal

    def __post_init__(self) -> None:
        if not self.symbol.strip() or self.side not in {"BUY", "SELL"}:
            raise ValueError("symbol and BUY/SELL side are required")
        for name in ("entry_price", "stop_loss", "margin_required_per_lot"):
            value = getattr(self, name)
            if not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        for name in ("daily_loss_fraction", "current_drawdown_fraction"):
            value = getattr(self, name)
            if not value.is_finite() or value < 0 or value > 1:
                raise ValueError(f"{name} must be in [0, 1]")
        if self.observed_at_utc.tzinfo is None or self.observed_at_utc.utcoffset() is None:
            raise ValueError("observed_at_utc must be timezone-aware")
        if self.open_positions < 0:
            raise ValueError("open_positions cannot be negative")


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


def assess_trade(
    policy: RiskPolicy,
    account: AccountSnapshot,
    quote: QuoteSnapshot,
    symbol_spec: SymbolSpec,
    proposal: TradeProposal,
    now_utc: datetime | None = None,
    max_market_data_age_seconds: int = 5,
) -> RiskAssessment:
    """Assess a proposal without network, model, broker or order side effects."""
    now = now_utc or datetime.now(timezone.utc)
    if (now.tzinfo is None or now.utcoffset() is None
            or now.utcoffset() != timezone.utc.utcoffset(now)):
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
    if quote.symbol != proposal.symbol or symbol_spec.symbol != proposal.symbol:
        return _reject(policy, "SYMBOL_DATA_MISMATCH")
    if proposal.open_positions >= policy.max_open_positions:
        return _reject(policy, "MAX_OPEN_POSITIONS")
    if proposal.daily_loss_fraction >= policy.max_daily_loss_fraction:
        return _reject(policy, "DAILY_LOSS_LIMIT")
    if proposal.current_drawdown_fraction >= policy.max_drawdown_fraction:
        return _reject(policy, "DRAWDOWN_LIMIT")
    if account.equity <= 0 or account.margin_free <= 0:
        return _reject(policy, "ACCOUNT_CAPACITY_UNAVAILABLE")
    if symbol_spec.tick_value <= 0 or symbol_spec.tick_size <= 0:
        return _reject(policy, "SYMBOL_TICK_VALUE_UNAVAILABLE")
    age = (now - quote.captured_at_utc).total_seconds()
    if age < 0 or age > max_market_data_age_seconds:
        return _reject(policy, "MARKET_DATA_STALE_OR_FUTURE")
    account_age = (now - account.captured_at_utc).total_seconds()
    spec_age = (now - symbol_spec.captured_at_utc).total_seconds()
    if min(account_age, spec_age) < 0 or max(account_age, spec_age) > 30:
        return _reject(policy, "ACCOUNT_OR_SYMBOL_SPEC_STALE")
    proposal_age = (now - proposal.observed_at_utc).total_seconds()
    if proposal_age < 0 or proposal_age > max_market_data_age_seconds:
        return _reject(policy, "TRADE_PROPOSAL_STALE")
    spread_points = (quote.ask - quote.bid) / symbol_spec.point
    if spread_points > policy.max_spread_points:
        return _reject(policy, "SPREAD_LIMIT")
    if proposal.side == "BUY" and not proposal.stop_loss < proposal.entry_price:
        return _reject(policy, "INVALID_BUY_STOP")
    if proposal.side == "SELL" and not proposal.stop_loss > proposal.entry_price:
        return _reject(policy, "INVALID_SELL_STOP")

    stop_distance = abs(proposal.entry_price - proposal.stop_loss)
    loss_per_lot = (stop_distance / symbol_spec.tick_size) * symbol_spec.tick_value
    if not loss_per_lot.is_finite() or loss_per_lot <= 0:
        return _reject(policy, "STOP_RISK_UNCALCULABLE")
    risk_budget = account.equity * policy.risk_per_trade_fraction
    raw_volume = risk_budget / loss_per_lot
    step_units = (raw_volume / symbol_spec.volume_step).to_integral_value(rounding=ROUND_DOWN)
    volume = step_units * symbol_spec.volume_step
    if volume < symbol_spec.volume_min:
        return _reject(policy, "MINIMUM_VOLUME_EXCEEDS_RISK_BUDGET")
    volume = min(volume, symbol_spec.volume_max)
    margin = volume * proposal.margin_required_per_lot
    if margin > account.margin_free * policy.max_margin_utilization_fraction:
        return _reject(policy, "MARGIN_UTILIZATION_LIMIT")
    loss = volume * loss_per_lot
    if loss > risk_budget:
        return _reject(policy, "RISK_BUDGET_EXCEEDED")
    return RiskAssessment(
        RiskDecision(RiskVerdict.APPROVE, (), str(policy.version)),
        volume, loss, margin,
    )
