"""Deterministic Fibonacci context from the latest confirmed impulse swings."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Sequence

from trader_eye_domain.market_data import OHLCBar
from trader_eye_domain.price_action import ConfirmedSwing, detect_confirmed_swings


class FibonacciDirection(StrEnum):
    BULLISH_IMPULSE = "BULLISH_IMPULSE"
    BEARISH_IMPULSE = "BEARISH_IMPULSE"


@dataclass(frozen=True, slots=True)
class FibonacciLevel:
    ratio: Decimal
    price: Decimal


@dataclass(frozen=True, slots=True)
class FibonacciReport:
    symbol: str
    timeframe: str
    direction: FibonacciDirection
    impulse_start: ConfirmedSwing
    impulse_end: ConfirmedSwing
    impulse_range: Decimal
    retracements: tuple[FibonacciLevel, ...]
    extensions: tuple[FibonacciLevel, ...]
    decision_role: str
    limitations: tuple[str, ...]
    as_of_utc: datetime


DEFAULT_RETRACEMENTS = (
    Decimal("0.236"), Decimal("0.382"), Decimal("0.500"),
    Decimal("0.618"), Decimal("0.786"),
)
DEFAULT_EXTENSIONS = (Decimal("1.272"), Decimal("1.618"))


def analyze_fibonacci(
    bars: Sequence[OHLCBar],
    *,
    retracement_ratios: tuple[Decimal, ...] = DEFAULT_RETRACEMENTS,
    extension_ratios: tuple[Decimal, ...] = DEFAULT_EXTENSIONS,
    left_bars: int = 2,
    right_bars: int = 2,
) -> FibonacciReport:
    if len(bars) < left_bars + right_bars + 3:
        raise ValueError("insufficient bars for a confirmed Fibonacci impulse")
    for name, ratios, lower, upper in (
        ("retracement", retracement_ratios, Decimal("0"), Decimal("1")),
        ("extension", extension_ratios, Decimal("1"), Decimal("10")),
    ):
        if not ratios or any(
            not value.is_finite() or value <= lower or value >= upper for value in ratios
        ):
            raise ValueError(f"{name} ratios are outside their valid range")
        if len(set(ratios)) != len(ratios):
            raise ValueError(f"{name} ratios must be unique")
    first = bars[0]
    for bar in bars:
        if (bar.symbol, bar.timeframe) != (first.symbol, first.timeframe):
            raise ValueError("Fibonacci input must contain one symbol and timeframe")
        if not bar.is_closed_at_capture:
            raise ValueError("Fibonacci input must contain closed bars")
    swings = detect_confirmed_swings(
        bars, left_bars=left_bars, right_bars=right_bars,
    )
    impulse: tuple[ConfirmedSwing, ConfirmedSwing] | None = None
    for index in range(len(swings) - 1, 0, -1):
        if swings[index - 1].kind != swings[index].kind:
            impulse = (swings[index - 1], swings[index])
            break
    if impulse is None:
        raise ValueError("no alternating pair of confirmed swings is available")
    start, end = impulse
    if start.kind == "LOW" and end.kind == "HIGH":
        direction = FibonacciDirection.BULLISH_IMPULSE
        low, high = start.price, end.price
    elif start.kind == "HIGH" and end.kind == "LOW":
        direction = FibonacciDirection.BEARISH_IMPULSE
        high, low = start.price, end.price
    else:
        raise ValueError("confirmed swing pair is not a valid impulse")
    impulse_range = high - low
    if impulse_range <= 0:
        raise ValueError("Fibonacci impulse range must be positive")
    if direction is FibonacciDirection.BULLISH_IMPULSE:
        retracements = tuple(
            FibonacciLevel(ratio, high - impulse_range * ratio)
            for ratio in retracement_ratios
        )
        extensions = tuple(
            FibonacciLevel(ratio, high + impulse_range * (ratio - Decimal("1")))
            for ratio in extension_ratios
        )
    else:
        retracements = tuple(
            FibonacciLevel(ratio, low + impulse_range * ratio)
            for ratio in retracement_ratios
        )
        extensions = tuple(
            FibonacciLevel(ratio, low - impulse_range * (ratio - Decimal("1")))
            for ratio in extension_ratios
        )
    return FibonacciReport(
        first.symbol, first.timeframe.value, direction, start, end, impulse_range,
        retracements, extensions, "CONTEXT_ONLY",
        ("FIBONACCI_LEVELS_ARE_NOT_STANDALONE_SIGNALS",
         "SWING_ANCHORS_REQUIRE_CLOSED_BAR_CONFIRMATION"),
        bars[-1].close_time_utc,
    )
