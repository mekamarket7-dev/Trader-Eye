"""Rule-based Wyckoff-style range events from closed OHLC bars."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Sequence

from trader_eye_domain.market_data import OHLCBar


@dataclass(frozen=True, slots=True)
class WyckoffEvent:
    event: str
    detected_at_utc: datetime
    bar_open_time_utc: datetime
    reference_range_high: Decimal
    reference_range_low: Decimal
    evidence: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WyckoffReport:
    symbol: str
    timeframe: str
    range_status: str
    range_high: Decimal | None
    range_low: Decimal | None
    range_width_to_atr: Decimal | None
    events: tuple[WyckoffEvent, ...]
    limitations: tuple[str, ...]
    as_of_utc: datetime


def analyze_wyckoff(
    bars: Sequence[OHLCBar],
    *,
    breakout_tolerance: Decimal,
    range_lookback: int = 20,
    atr_period: int = 14,
    strength_atr_multiple: Decimal = Decimal("1.5"),
    close_location_threshold: Decimal = Decimal("0.75"),
    max_range_atr_multiple: Decimal = Decimal("5"),
) -> WyckoffReport:
    if not bars:
        raise ValueError("Wyckoff analysis requires bars")
    if not breakout_tolerance.is_finite() or breakout_tolerance <= 0:
        raise ValueError("breakout_tolerance must be positive in symbol price units")
    if type(range_lookback) is not int or range_lookback < 5:
        raise ValueError("range_lookback must be an integer >= 5")
    if type(atr_period) is not int or atr_period < 2:
        raise ValueError("atr_period must be an integer >= 2")
    for name, value in (
        ("strength_atr_multiple", strength_atr_multiple),
        ("max_range_atr_multiple", max_range_atr_multiple),
    ):
        if not value.is_finite() or value <= 0:
            raise ValueError(f"{name} must be finite and positive")
    if not close_location_threshold.is_finite() or not (
        Decimal("0.5") < close_location_threshold < Decimal("1")
    ):
        raise ValueError("close_location_threshold must be between 0.5 and 1")

    first = bars[0]
    previous_time: datetime | None = None
    true_ranges: list[Decimal] = []
    for index, bar in enumerate(bars):
        if (bar.symbol, bar.timeframe) != (first.symbol, first.timeframe):
            raise ValueError("Wyckoff input must contain one symbol and timeframe")
        if previous_time is not None and bar.open_time_utc <= previous_time:
            raise ValueError("Wyckoff bars must be strictly chronological")
        if not bar.is_closed_at_capture:
            raise ValueError("Wyckoff analysis requires closed bars")
        previous_time = bar.open_time_utc
        if index == 0:
            true_ranges.append(bar.high - bar.low)
        else:
            prior = bars[index - 1]
            true_ranges.append(max(
                bar.high - bar.low,
                abs(bar.high - prior.close),
                abs(bar.low - prior.close),
            ))

    events: list[WyckoffEvent] = []
    for index in range(range_lookback, len(bars)):
        bar = bars[index]
        prior_range = bars[index - range_lookback:index]
        range_high = max(item.high for item in prior_range)
        range_low = min(item.low for item in prior_range)
        bar_range = bar.high - bar.low
        close_location = (
            (bar.close - bar.low) / bar_range if bar_range > 0 else Decimal("0.5")
        )
        atr = (
            sum(true_ranges[index - atr_period:index], Decimal("0")) / Decimal(atr_period)
            if index >= atr_period else Decimal("0")
        )
        strength = bar_range >= atr * strength_atr_multiple if atr > 0 else False
        if bar.low < range_low - breakout_tolerance and bar.close > range_low:
            events.append(WyckoffEvent(
                "SPRING", bar.close_time_utc, bar.open_time_utc, range_high, range_low,
                ("LOW_TRADED_BELOW_PRIOR_RANGE", "CLOSE_RETURNED_ABOVE_PRIOR_RANGE_LOW"),
            ))
        elif bar.high > range_high + breakout_tolerance and bar.close < range_high:
            events.append(WyckoffEvent(
                "UPTHRUST", bar.close_time_utc, bar.open_time_utc, range_high, range_low,
                ("HIGH_TRADED_ABOVE_PRIOR_RANGE", "CLOSE_RETURNED_BELOW_PRIOR_RANGE_HIGH"),
            ))
        elif strength and bar.close > range_high + breakout_tolerance and (
            close_location >= close_location_threshold
        ):
            events.append(WyckoffEvent(
                "SIGN_OF_STRENGTH", bar.close_time_utc, bar.open_time_utc,
                range_high, range_low,
                ("CLOSE_EXPANDED_ABOVE_PRIOR_RANGE", "RANGE_EXPANSION_CONFIRMED"),
            ))
        elif strength and bar.close < range_low - breakout_tolerance and (
            close_location <= Decimal("1") - close_location_threshold
        ):
            events.append(WyckoffEvent(
                "SIGN_OF_WEAKNESS", bar.close_time_utc, bar.open_time_utc,
                range_high, range_low,
                ("CLOSE_EXPANDED_BELOW_PRIOR_RANGE", "RANGE_EXPANSION_CONFIRMED"),
            ))

    for event in tuple(events):
        if event.event == "SPRING":
            for bar in bars:
                if bar.open_time_utc <= event.bar_open_time_utc:
                    continue
                if bar.low <= event.reference_range_low + breakout_tolerance and (
                    bar.close > event.reference_range_low
                ):
                    events.append(WyckoffEvent(
                        "TEST_AFTER_SPRING", bar.close_time_utc, bar.open_time_utc,
                        event.reference_range_high, event.reference_range_low,
                        ("RETEST_HELD_ABOVE_SPRING_REFERENCE",),
                    ))
                    break
        elif event.event == "UPTHRUST":
            for bar in bars:
                if bar.open_time_utc <= event.bar_open_time_utc:
                    continue
                if bar.high >= event.reference_range_high - breakout_tolerance and (
                    bar.close < event.reference_range_high
                ):
                    events.append(WyckoffEvent(
                        "TEST_AFTER_UPTHRUST", bar.close_time_utc, bar.open_time_utc,
                        event.reference_range_high, event.reference_range_low,
                        ("RETEST_HELD_BELOW_UPTHRUST_REFERENCE",),
                    ))
                    break

    latest_range_high: Decimal | None = None
    latest_range_low: Decimal | None = None
    width_to_atr: Decimal | None = None
    range_status = "INSUFFICIENT_HISTORY"
    if len(bars) >= range_lookback and len(bars) >= atr_period + 1:
        recent = bars[-range_lookback:]
        latest_range_high = max(item.high for item in recent)
        latest_range_low = min(item.low for item in recent)
        atr = sum(true_ranges[-atr_period:], Decimal("0")) / Decimal(atr_period)
        width_to_atr = (
            (latest_range_high - latest_range_low) / atr if atr > 0 else None
        )
        range_status = (
            "TRADING_RANGE_CANDIDATE"
            if width_to_atr is not None and width_to_atr <= max_range_atr_multiple
            else "NO_CLEAR_TRADING_RANGE"
        )
    return WyckoffReport(
        first.symbol, first.timeframe.value, range_status,
        latest_range_high, latest_range_low, width_to_atr, tuple(events),
        ("WYCKOFF_EVENT_LABELS_ARE_RULE_BASED_CANDIDATES_NOT_CERTAIN_CAUSES",
         "TICK_VOLUME_IS_NOT_CENTRALIZED_EXCHANGE_VOLUME",
         "EVENTS_ARE_CONTEXT_ONLY_AND_DO_NOT_CREATE_ORDERS"),
        bars[-1].close_time_utc,
    )
