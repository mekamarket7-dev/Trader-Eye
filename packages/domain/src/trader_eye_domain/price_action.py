"""Non-repainting price-action structure from confirmed OHLC swings."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Sequence

from trader_eye_domain.market_data import OHLCBar


class StructureDirection(StrEnum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    MIXED = "MIXED"
    UNKNOWN = "UNKNOWN"


class StructureBreak(StrEnum):
    NONE = "NONE"
    BULLISH_BOS = "BULLISH_BOS"
    BEARISH_BOS = "BEARISH_BOS"
    BULLISH_CHOCH = "BULLISH_CHOCH"
    BEARISH_CHOCH = "BEARISH_CHOCH"


@dataclass(frozen=True, slots=True)
class ConfirmedSwing:
    kind: str
    pivot_time_utc: datetime
    confirmed_at_utc: datetime
    price: Decimal


@dataclass(frozen=True, slots=True)
class PriceActionReport:
    symbol: str
    timeframe: str
    direction: StructureDirection
    latest_swing_high: ConfirmedSwing | None
    latest_swing_low: ConfirmedSwing | None
    break_state: StructureBreak
    swings: tuple[ConfirmedSwing, ...]
    evidence: tuple[str, ...]
    as_of_utc: datetime


def detect_confirmed_swings(
    bars: Sequence[OHLCBar], *, left_bars: int = 2, right_bars: int = 2,
) -> tuple[ConfirmedSwing, ...]:
    if type(left_bars) is not int or left_bars < 1:
        raise ValueError("left_bars must be a positive integer")
    if type(right_bars) is not int or right_bars < 1:
        raise ValueError("right_bars must be a positive integer")
    if not bars:
        return ()
    symbol, timeframe = bars[0].symbol, bars[0].timeframe
    previous_time: datetime | None = None
    for bar in bars:
        if (bar.symbol, bar.timeframe) != (symbol, timeframe):
            raise ValueError("swing input must contain one symbol and timeframe")
        if previous_time is not None and bar.open_time_utc <= previous_time:
            raise ValueError("swing bars must be strictly chronological")
        previous_time = bar.open_time_utc

    result: list[ConfirmedSwing] = []
    for index in range(left_bars, len(bars) - right_bars):
        candidate = bars[index]
        neighborhood = bars[index - left_bars:index + right_bars + 1]
        other_highs = [bar.high for offset, bar in enumerate(neighborhood)
                       if offset != left_bars]
        other_lows = [bar.low for offset, bar in enumerate(neighborhood)
                      if offset != left_bars]
        if candidate.high > max(other_highs):
            result.append(ConfirmedSwing(
                "HIGH", candidate.open_time_utc,
                bars[index + right_bars].close_time_utc, candidate.high,
            ))
        if candidate.low < min(other_lows):
            result.append(ConfirmedSwing(
                "LOW", candidate.open_time_utc,
                bars[index + right_bars].close_time_utc, candidate.low,
            ))
    return tuple(sorted(result, key=lambda item: (item.confirmed_at_utc, item.kind)))


def analyze_price_action(
    bars: Sequence[OHLCBar], *, left_bars: int = 2, right_bars: int = 2,
) -> PriceActionReport:
    if len(bars) < left_bars + right_bars + 1:
        raise ValueError("insufficient bars for confirmed price-action swings")
    swings = detect_confirmed_swings(
        bars, left_bars=left_bars, right_bars=right_bars,
    )
    highs = tuple(item for item in swings if item.kind == "HIGH")
    lows = tuple(item for item in swings if item.kind == "LOW")
    direction = StructureDirection.UNKNOWN
    if len(highs) >= 2 and len(lows) >= 2:
        higher_highs = highs[-1].price > highs[-2].price
        higher_lows = lows[-1].price > lows[-2].price
        lower_highs = highs[-1].price < highs[-2].price
        lower_lows = lows[-1].price < lows[-2].price
        if higher_highs and higher_lows:
            direction = StructureDirection.BULLISH
        elif lower_highs and lower_lows:
            direction = StructureDirection.BEARISH
        else:
            direction = StructureDirection.MIXED

    latest_high = highs[-1] if highs else None
    latest_low = lows[-1] if lows else None
    current = bars[-1]
    break_state = StructureBreak.NONE
    evidence: list[str] = [
        f"CONFIRMED_SWINGS={len(swings)}",
        f"STRUCTURE={direction.value}",
    ]
    if latest_high is not None and current.close > latest_high.price:
        break_state = (
            StructureBreak.BULLISH_CHOCH
            if direction is StructureDirection.BEARISH
            else StructureBreak.BULLISH_BOS
        )
        evidence.append("CLOSE_ABOVE_LAST_CONFIRMED_SWING_HIGH")
    elif latest_low is not None and current.close < latest_low.price:
        break_state = (
            StructureBreak.BEARISH_CHOCH
            if direction is StructureDirection.BULLISH
            else StructureBreak.BEARISH_BOS
        )
        evidence.append("CLOSE_BELOW_LAST_CONFIRMED_SWING_LOW")
    else:
        evidence.append("NO_CONFIRMED_STRUCTURE_BREAK")
    return PriceActionReport(
        current.symbol, current.timeframe.value, direction,
        latest_high, latest_low, break_state, swings, tuple(evidence),
        current.close_time_utc,
    )
