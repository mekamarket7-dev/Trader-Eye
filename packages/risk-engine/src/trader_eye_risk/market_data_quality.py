"""Deterministic validation of market-data freshness and executable quote quality.

This module is deliberately dependency-free and has no broker/network side effects.
It validates observations before they can be consumed by risk or analysis components.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Mapping, Sequence

from trader_eye_domain.models import QuoteSnapshot, SymbolSpec


class MarketDataQualityStatus(StrEnum):
    READY = "READY"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class MarketDataQualityReport:
    status: MarketDataQualityStatus
    checked_symbols: tuple[str, ...]
    reason_codes: tuple[str, ...]
    spread_points_by_symbol: tuple[tuple[str, Decimal], ...]
    calculated_at_utc: datetime

    @property
    def is_usable(self) -> bool:
        return self.status is MarketDataQualityStatus.READY


def _require_utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


def evaluate_market_data_quality(
    *,
    required_symbols: Sequence[str],
    quotes: Mapping[str, QuoteSnapshot],
    symbol_specs: Mapping[str, SymbolSpec],
    now_utc: datetime,
    max_quote_capture_age_seconds: int = 5,
    max_quote_source_age_seconds: int = 10,
    max_source_future_skew_seconds: int = 2,
    max_symbol_spec_age_seconds: int = 300,
    max_spread_points: Decimal | None = None,
) -> MarketDataQualityReport:
    """Validate required quotes and execution-critical symbol metadata.

    Capture time and broker source time are checked independently. A recently
    fetched but stale cached tick is not fresh. Symbol metadata needed to price
    and size risk must also be present; unavailable tick value, tick size or
    contract size rejects the symbol rather than silently treating it as zero.
    Spread limits are policy supplied; no broker-specific default is invented.
    """
    _require_utc(now_utc, "now_utc")
    limits = (
        max_quote_capture_age_seconds,
        max_quote_source_age_seconds,
        max_source_future_skew_seconds,
        max_symbol_spec_age_seconds,
    )
    if any(type(value) is not int or value <= 0 for value in limits):
        raise ValueError("market-data age limits must be positive integers")
    if max_spread_points is not None and (
        not isinstance(max_spread_points, Decimal)
        or not max_spread_points.is_finite()
        or max_spread_points <= 0
    ):
        raise ValueError("max_spread_points must be a finite positive Decimal")
    if not required_symbols or any(
        not isinstance(symbol, str) or not symbol.strip() for symbol in required_symbols
    ):
        raise ValueError("required_symbols must contain non-empty symbol names")
    normalized = tuple(dict.fromkeys(symbol.strip().upper() for symbol in required_symbols))
    reasons: list[str] = []
    spreads: list[tuple[str, Decimal]] = []

    for symbol in normalized:
        quote = quotes.get(symbol)
        spec = symbol_specs.get(symbol)
        if quote is None:
            reasons.append(f"{symbol}:QUOTE_MISSING")
            continue
        if spec is None:
            reasons.append(f"{symbol}:SYMBOL_SPEC_MISSING")
            continue
        if quote.symbol.upper() != symbol or spec.symbol.upper() != symbol:
            reasons.append(f"{symbol}:SYMBOL_IDENTITY_MISMATCH")
            continue

        _require_utc(quote.captured_at_utc, f"{symbol}.quote.captured_at_utc")
        _require_utc(spec.captured_at_utc, f"{symbol}.spec.captured_at_utc")
        capture_age = (now_utc - quote.captured_at_utc).total_seconds()
        if capture_age < 0 or capture_age > max_quote_capture_age_seconds:
            reasons.append(f"{symbol}:QUOTE_CAPTURE_STALE_OR_FUTURE")

        source_time = datetime.fromtimestamp(quote.time_msc / 1000, tz=timezone.utc)
        source_age = (now_utc - source_time).total_seconds()
        if source_age < -max_source_future_skew_seconds:
            reasons.append(f"{symbol}:QUOTE_SOURCE_FUTURE")
        elif source_age > max_quote_source_age_seconds:
            reasons.append(f"{symbol}:QUOTE_SOURCE_STALE")

        spec_age = (now_utc - spec.captured_at_utc).total_seconds()
        if spec_age < 0 or spec_age > max_symbol_spec_age_seconds:
            reasons.append(f"{symbol}:SYMBOL_SPEC_STALE_OR_FUTURE")
        if spec.trade_mode == 0:
            reasons.append(f"{symbol}:SYMBOL_TRADING_DISABLED")
        if spec.point <= 0:
            reasons.append(f"{symbol}:SYMBOL_POINT_INVALID")
            continue
        if spec.tick_size <= 0:
            reasons.append(f"{symbol}:SYMBOL_TICK_SIZE_INVALID")
        if spec.tick_value <= 0:
            reasons.append(f"{symbol}:SYMBOL_TICK_VALUE_UNAVAILABLE")
        if spec.contract_size <= 0:
            reasons.append(f"{symbol}:SYMBOL_CONTRACT_SIZE_UNAVAILABLE")

        spread_points = (quote.ask - quote.bid) / spec.point
        spreads.append((symbol, spread_points))
        if spread_points < 0:
            reasons.append(f"{symbol}:CROSSED_MARKET")
        if max_spread_points is not None and spread_points > max_spread_points:
            reasons.append(f"{symbol}:SPREAD_LIMIT_EXCEEDED")

    unique_reasons = tuple(dict.fromkeys(reasons))
    return MarketDataQualityReport(
        status=(
            MarketDataQualityStatus.REJECTED
            if unique_reasons else MarketDataQualityStatus.READY
        ),
        checked_symbols=normalized,
        reason_codes=unique_reasons,
        spread_points_by_symbol=tuple(sorted(spreads)),
        calculated_at_utc=now_utc,
    )
