"""Measurable liquidity and SMC-style OHLC events with no-look-ahead rules."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Sequence

from trader_eye_domain.market_data import OHLCBar
from trader_eye_domain.price_action import ConfirmedSwing, detect_confirmed_swings


@dataclass(frozen=True, slots=True)
class LiquidityPool:
    kind: str
    first_swing: ConfirmedSwing
    second_swing: ConfirmedSwing
    level: Decimal
    distance: Decimal


@dataclass(frozen=True, slots=True)
class LiquiditySweep:
    kind: str
    reference_level: Decimal
    detected_at_utc: datetime
    bar_open_time_utc: datetime
    wick_extreme: Decimal
    close_price: Decimal


@dataclass(frozen=True, slots=True)
class FairValueGap:
    direction: str
    lower_price: Decimal
    upper_price: Decimal
    detected_at_utc: datetime
    first_bar_open_time_utc: datetime
    third_bar_open_time_utc: datetime


@dataclass(frozen=True, slots=True)
class DisplacementBar:
    direction: str
    detected_at_utc: datetime
    body_fraction: Decimal
    range_to_atr: Decimal


@dataclass(frozen=True, slots=True)
class LiquidityReport:
    symbol: str
    timeframe: str
    equal_high_pools: tuple[LiquidityPool, ...]
    equal_low_pools: tuple[LiquidityPool, ...]
    sweeps: tuple[LiquiditySweep, ...]
    fair_value_gaps: tuple[FairValueGap, ...]
    displacement_bars: tuple[DisplacementBar, ...]
    dealing_range_high: Decimal
    dealing_range_low: Decimal
    equilibrium: Decimal
    current_location: str
    evidence: tuple[str, ...]
    limitations: tuple[str, ...]
    as_of_utc: datetime


def _validate_bars(bars: Sequence[OHLCBar]) -> None:
    if not bars:
        raise ValueError("liquidity analysis requires bars")
    first = bars[0]
    previous: datetime | None = None
    for bar in bars:
        if (bar.symbol, bar.timeframe) != (first.symbol, first.timeframe):
            raise ValueError("liquidity input must contain one symbol and timeframe")
        if previous is not None and bar.open_time_utc <= previous:
            raise ValueError("liquidity bars must be strictly chronological")
        if not bar.is_closed_at_capture:
            raise ValueError("liquidity analysis requires closed bars")
        previous = bar.open_time_utc


def analyze_liquidity(
    bars: Sequence[OHLCBar],
    *,
    equal_tolerance: Decimal,
    left_bars: int = 2,
    right_bars: int = 2,
    atr_period: int = 14,
    displacement_body_fraction: Decimal = Decimal("0.65"),
    displacement_atr_multiple: Decimal = Decimal("1.5"),
    dealing_range_lookback: int = 50,
) -> LiquidityReport:
    _validate_bars(bars)
    if not equal_tolerance.is_finite() or equal_tolerance <= 0:
        raise ValueError("equal_tolerance must be finite and positive in symbol price units")
    if type(atr_period) is not int or atr_period < 2:
        raise ValueError("atr_period must be an integer >= 2")
    if not displacement_body_fraction.is_finite() or not (
        Decimal("0") < displacement_body_fraction <= Decimal("1")
    ):
        raise ValueError("displacement_body_fraction must be in (0, 1]")
    if not displacement_atr_multiple.is_finite() or displacement_atr_multiple <= 0:
        raise ValueError("displacement_atr_multiple must be positive")
    if type(dealing_range_lookback) is not int or dealing_range_lookback < 2:
        raise ValueError("dealing_range_lookback must be an integer >= 2")

    swings = detect_confirmed_swings(
        bars, left_bars=left_bars, right_bars=right_bars,
    )
    highs = tuple(item for item in swings if item.kind == "HIGH")
    lows = tuple(item for item in swings if item.kind == "LOW")
    equal_highs: list[LiquidityPool] = []
    equal_lows: list[LiquidityPool] = []
    for collection, target in ((highs, equal_highs), (lows, equal_lows)):
        for left, right in zip(collection, collection[1:], strict=False):
            distance = abs(left.price - right.price)
            if distance <= equal_tolerance:
                target.append(LiquidityPool(
                    left.kind, left, right, (left.price + right.price) / Decimal("2"),
                    distance,
                ))

    sweeps: list[LiquiditySweep] = []
    for swing in swings:
        for bar in bars:
            if bar.open_time_utc < swing.confirmed_at_utc:
                continue
            if swing.kind == "HIGH" and (
                bar.high > swing.price + equal_tolerance and bar.close < swing.price
            ):
                sweeps.append(LiquiditySweep(
                    "BUY_SIDE_LIQUIDITY_SWEEP", swing.price, bar.close_time_utc,
                    bar.open_time_utc, bar.high, bar.close,
                ))
            elif swing.kind == "LOW" and (
                bar.low < swing.price - equal_tolerance and bar.close > swing.price
            ):
                sweeps.append(LiquiditySweep(
                    "SELL_SIDE_LIQUIDITY_SWEEP", swing.price, bar.close_time_utc,
                    bar.open_time_utc, bar.low, bar.close,
                ))

    gaps: list[FairValueGap] = []
    for index in range(2, len(bars)):
        first_bar, third_bar = bars[index - 2], bars[index]
        if third_bar.low > first_bar.high:
            gaps.append(FairValueGap(
                "BULLISH", first_bar.high, third_bar.low, third_bar.close_time_utc,
                first_bar.open_time_utc, third_bar.open_time_utc,
            ))
        elif third_bar.high < first_bar.low:
            gaps.append(FairValueGap(
                "BEARISH", third_bar.high, first_bar.low, third_bar.close_time_utc,
                first_bar.open_time_utc, third_bar.open_time_utc,
            ))

    true_ranges: list[Decimal] = []
    for index, bar in enumerate(bars):
        if index == 0:
            true_ranges.append(bar.high - bar.low)
        else:
            previous = bars[index - 1]
            true_ranges.append(max(
                bar.high - bar.low,
                abs(bar.high - previous.close),
                abs(bar.low - previous.close),
            ))
    displacements: list[DisplacementBar] = []
    for index in range(atr_period, len(bars)):
        bar = bars[index]
        prior_atr = sum(
            true_ranges[index - atr_period:index], Decimal("0")
        ) / Decimal(atr_period)
        bar_range = bar.high - bar.low
        body = abs(bar.close - bar.open)
        body_fraction = body / bar_range if bar_range > 0 else Decimal("0")
        range_to_atr = bar_range / prior_atr if prior_atr > 0 else Decimal("0")
        if (
            body_fraction >= displacement_body_fraction
            and range_to_atr >= displacement_atr_multiple
        ):
            displacements.append(DisplacementBar(
                "BULLISH" if bar.close > bar.open else "BEARISH",
                bar.close_time_utc, body_fraction, range_to_atr,
            ))

    range_bars = bars[-dealing_range_lookback:]
    range_high = max(bar.high for bar in range_bars)
    range_low = min(bar.low for bar in range_bars)
    equilibrium = (range_high + range_low) / Decimal("2")
    current_location = (
        "PREMIUM" if bars[-1].close > equilibrium
        else "DISCOUNT" if bars[-1].close < equilibrium
        else "EQUILIBRIUM"
    )
    evidence = (
        f"SWINGS_CONFIRMED={len(swings)}",
        f"EQUAL_HIGH_POOLS={len(equal_highs)}",
        f"EQUAL_LOW_POOLS={len(equal_lows)}",
        f"LIQUIDITY_SWEEPS={len(sweeps)}",
        f"FAIR_VALUE_GAPS={len(gaps)}",
        f"DISPLACEMENT_BARS={len(displacements)}",
        f"CURRENT_LOCATION={current_location}",
    )
    return LiquidityReport(
        bars[0].symbol, bars[0].timeframe.value,
        tuple(equal_highs), tuple(equal_lows), tuple(sweeps), tuple(gaps),
        tuple(displacements), range_high, range_low, equilibrium,
        current_location, evidence,
        ("SPOT_FX_HAS_NO_CENTRALIZED_GLOBAL_ORDER_BOOK",
         "OHLC_SWEEPS_AND_GAPS_ARE_PRICE_ACTION_PROXIES_NOT_EXCHANGE_ORDER_FLOW"),
        bars[-1].close_time_utc,
    )
