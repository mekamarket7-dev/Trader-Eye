"""Deterministic OHLC history integrity checks with caller-supplied session expectations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence

from trader_eye_domain.market_data import OHLCBar


@dataclass(frozen=True, slots=True)
class BarSeriesQualityReport:
    is_usable: bool
    symbol: str
    timeframe: str
    bar_count: int
    reason_codes: tuple[str, ...]
    missing_open_times_utc: tuple[datetime, ...]
    checked_at_utc: datetime


def _require_utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


def evaluate_bar_series_quality(
    *,
    symbol: str,
    bars: Sequence[OHLCBar],
    expected_open_times_utc: Sequence[datetime],
    now_utc: datetime,
    max_latest_bar_age_seconds: int,
) -> BarSeriesQualityReport:
    """Reject duplicates, disorder, missing expected bars and stale/forming bars.

    Expected timestamps must come from a broker/session-aware calendar. This
    function deliberately does not infer weekend or holiday trading sessions.
    """
    _require_utc(now_utc, "now_utc")
    if not symbol or symbol != symbol.upper():
        raise ValueError("symbol must be a non-empty uppercase broker symbol")
    if type(max_latest_bar_age_seconds) is not int or max_latest_bar_age_seconds <= 0:
        raise ValueError("max_latest_bar_age_seconds must be a positive integer")
    expected = tuple(expected_open_times_utc)
    for index, opened in enumerate(expected):
        _require_utc(opened, f"expected_open_times_utc[{index}]")
    if len(set(expected)) != len(expected):
        raise ValueError("expected_open_times_utc must not contain duplicates")
    if any(left >= right for left, right in zip(expected, expected[1:], strict=False)):
        raise ValueError("expected_open_times_utc must be strictly increasing")

    reasons: list[str] = []
    if not bars:
        reasons.append("BAR_SERIES_EMPTY")
        timeframe = ""
    else:
        timeframe = bars[0].timeframe.value
        if any(bar.symbol != symbol for bar in bars):
            reasons.append("BAR_SYMBOL_MISMATCH")
        if any(bar.timeframe != bars[0].timeframe for bar in bars):
            reasons.append("BAR_TIMEFRAME_MISMATCH")
        opens = tuple(bar.open_time_utc for bar in bars)
        if len(set(opens)) != len(opens):
            reasons.append("BAR_DUPLICATE_TIMESTAMP")
        if any(left >= right for left, right in zip(opens, opens[1:], strict=False)):
            reasons.append("BAR_ORDER_INVALID")
        for index, bar in enumerate(bars):
            if bar.open_time_utc >= now_utc:
                reasons.append(f"BAR_{index}_FUTURE")
            if not bar.is_closed_at_capture or bar.close_time_utc > now_utc:
                reasons.append(f"BAR_{index}_NOT_CLOSED")
        if bars[-1].close_time_utc <= now_utc:
            latest_age = (now_utc - bars[-1].close_time_utc).total_seconds()
            if latest_age > max_latest_bar_age_seconds:
                reasons.append("LATEST_BAR_STALE")

    actual = {bar.open_time_utc for bar in bars}
    missing = tuple(opened for opened in expected if opened not in actual)
    if missing:
        reasons.append("EXPECTED_BARS_MISSING")

    unique_reasons = tuple(dict.fromkeys(reasons))
    return BarSeriesQualityReport(
        is_usable=not unique_reasons,
        symbol=symbol,
        timeframe=timeframe,
        bar_count=len(bars),
        reason_codes=unique_reasons,
        missing_open_times_utc=missing,
        checked_at_utc=now_utc,
    )
