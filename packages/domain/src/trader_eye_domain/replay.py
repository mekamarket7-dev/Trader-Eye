"""Deterministic, no-lookahead replay primitives for historical OHLC bars."""
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from trader_eye_domain.market_data import OHLCBar


@dataclass(frozen=True, slots=True)
class BarGap:
    symbol: str
    timeframe: str
    previous_open_time_utc: datetime
    next_open_time_utc: datetime
    missing_intervals: int
    classification: str = "UNCLASSIFIED_SESSION_GAP"


@dataclass(frozen=True, slots=True)
class ReplayFrame:
    index: int
    bar: OHLCBar
    prior_bars: tuple[OHLCBar, ...]
    gap_before: BarGap | None


def replay_bars(bars: Iterable[OHLCBar], *, lookback: int = 0) -> tuple[ReplayFrame, ...]:
    """Replay in supplied order; rejects duplicates/out-of-order and never exposes future bars.

    Gaps are reported, not automatically treated as feed failures: without an explicit
    broker session calendar a weekend/holiday closure cannot be distinguished safely.
    """
    if type(lookback) is not int or lookback < 0:
        raise ValueError("lookback must be a non-negative integer")
    rows = tuple(bars)
    if not rows:
        return ()
    frames: list[ReplayFrame] = []
    previous: OHLCBar | None = None
    for index, bar in enumerate(rows):
        if previous is not None:
            if (bar.symbol, bar.timeframe) != (previous.symbol, previous.timeframe):
                raise ValueError("a replay batch must contain one symbol and timeframe")
            delta = bar.open_time_utc - previous.open_time_utc
            if delta.total_seconds() <= 0:
                raise ValueError("bars must be strictly chronological without duplicates")
            seconds = delta.total_seconds()
            if seconds % bar.timeframe.seconds != 0:
                raise ValueError("bar timestamps are not aligned to the timeframe interval")
            intervals = int(seconds // bar.timeframe.seconds)
            gap = (
                BarGap(
                    bar.symbol, bar.timeframe.value, previous.open_time_utc,
                    bar.open_time_utc, intervals - 1,
                )
                if intervals > 1 else None
            )
        else:
            gap = None
        start = max(0, index - lookback)
        frames.append(ReplayFrame(index, bar, rows[start:index], gap))
        previous = bar
    return tuple(frames)
