"""Canonical closed OHLC bars from broker market data.

Bars represent broker-provided prices. Tick volume is not centralized FX volume.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import StrEnum


class BarTimeframe(StrEnum):
    M1 = "M1"
    M5 = "M5"
    M15 = "M15"
    M30 = "M30"
    H1 = "H1"
    H4 = "H4"
    D1 = "D1"

    @property
    def seconds(self) -> int:
        return {
            BarTimeframe.M1: 60, BarTimeframe.M5: 300,
            BarTimeframe.M15: 900, BarTimeframe.M30: 1800,
            BarTimeframe.H1: 3600, BarTimeframe.H4: 14400,
            BarTimeframe.D1: 86400,
        }[self]

    @property
    def duration(self) -> timedelta:
        return timedelta(seconds=self.seconds)


def _utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


@dataclass(frozen=True, slots=True)
class OHLCBar:
    symbol: str
    timeframe: BarTimeframe
    open_time_utc: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    tick_volume: int
    spread_points: int
    real_volume: int
    captured_at_utc: datetime
    source: str = "MT5"

    def __post_init__(self) -> None:
        if not self.symbol.strip() or self.symbol != self.symbol.upper():
            raise ValueError("bar symbol must be non-empty uppercase broker symbol")
        if not isinstance(self.timeframe, BarTimeframe):
            raise ValueError("bar timeframe must be a BarTimeframe")
        _utc(self.open_time_utc, "open_time_utc")
        _utc(self.captured_at_utc, "captured_at_utc")
        if self.open_time_utc >= self.captured_at_utc:
            raise ValueError("bar open time must precede capture time")
        prices = (self.open, self.high, self.low, self.close)
        if any(not value.is_finite() or value <= 0 for value in prices):
            raise ValueError("OHLC prices must be finite and positive")
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("bar high is inconsistent with OHLC")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("bar low is inconsistent with OHLC")
        for name in ("tick_volume", "spread_points", "real_volume"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if not self.source.strip():
            raise ValueError("bar source is required")

    @property
    def close_time_utc(self) -> datetime:
        return self.open_time_utc + self.timeframe.duration

    @property
    def is_closed_at_capture(self) -> bool:
        return self.close_time_utc <= self.captured_at_utc
