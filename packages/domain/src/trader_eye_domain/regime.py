"""Deterministic OHLC market-regime classifier with explicit calibrated thresholds."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Sequence

from trader_eye_domain.market_data import OHLCBar


class MarketRegime(StrEnum):
    TRENDING = "TRENDING"
    RANGING = "RANGING"
    BREAKOUT = "BREAKOUT"
    HIGH_VOLATILITY = "HIGH_VOLATILITY"
    TRANSITION = "TRANSITION"
    UNCERTAIN = "UNCERTAIN"


@dataclass(frozen=True, slots=True)
class RegimeThresholds:
    lookback: int
    minimum_bars: int
    trending_adx: Decimal
    ranging_adx: Decimal
    trending_efficiency: Decimal
    high_volatility_atr_fraction: Decimal
    breakout_atr_expansion_ratio: Decimal

    def __post_init__(self) -> None:
        if type(self.lookback) is not int or self.lookback < 5:
            raise ValueError("lookback must be an integer >= 5")
        if type(self.minimum_bars) is not int or self.minimum_bars < 2 * self.lookback + 1:
            raise ValueError("minimum_bars must be at least 2 * lookback + 1 for ADX warm-up")
        for name in (
            "trending_adx", "ranging_adx", "trending_efficiency",
            "high_volatility_atr_fraction", "breakout_atr_expansion_ratio",
        ):
            value = getattr(self, name)
            if not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        if self.ranging_adx >= self.trending_adx:
            raise ValueError("ranging_adx must be below trending_adx")
        if self.trending_efficiency > 1:
            raise ValueError("trending_efficiency cannot exceed one")


@dataclass(frozen=True, slots=True)
class MarketRegimeReport:
    symbol: str
    timeframe: str
    regime: MarketRegime
    bars_used: int
    adx: Decimal | None
    efficiency_ratio: Decimal | None
    atr_fraction: Decimal | None
    atr_expansion_ratio: Decimal | None
    evidence: tuple[str, ...]
    calculated_at_utc: datetime


def _mean(values: Sequence[Decimal]) -> Decimal:
    return sum(values, Decimal("0")) / Decimal(len(values))


def classify_market_regime(
    bars: Sequence[OHLCBar], thresholds: RegimeThresholds,
) -> MarketRegimeReport:
    if len(bars) < thresholds.minimum_bars:
        raise ValueError("insufficient bars for the configured regime lookback")
    symbol, timeframe = bars[-1].symbol, bars[-1].timeframe
    previous = None
    for bar in bars:
        if (bar.symbol, bar.timeframe) != (symbol, timeframe):
            raise ValueError("regime input must contain one symbol and timeframe")
        if previous is not None and bar.open_time_utc <= previous.open_time_utc:
            raise ValueError("regime bars must be strictly chronological")
        previous = bar

    window = tuple(bars[-(thresholds.lookback + 1):])
    true_ranges: list[Decimal] = []
    plus_dm: list[Decimal] = []
    minus_dm: list[Decimal] = []
    for previous_bar, current in zip(bars, bars[1:], strict=False):
        up = current.high - previous_bar.high
        down = previous_bar.low - current.low
        plus_dm.append(up if up > down and up > 0 else Decimal("0"))
        minus_dm.append(down if down > up and down > 0 else Decimal("0"))
        true_ranges.append(max(
            current.high - current.low,
            abs(current.high - previous_bar.close),
            abs(current.low - previous_bar.close),
        ))

    period = thresholds.lookback
    smoothed_tr = sum(true_ranges[:period], Decimal("0"))
    smoothed_plus = sum(plus_dm[:period], Decimal("0"))
    smoothed_minus = sum(minus_dm[:period], Decimal("0"))
    prior_smoothed_tr = smoothed_tr
    dx_values: list[Decimal] = []
    for index in range(period, len(true_ranges)):
        previous_smoothed_tr = smoothed_tr
        smoothed_tr = smoothed_tr - smoothed_tr / period + true_ranges[index]
        if index == len(true_ranges) - 1:
            prior_smoothed_tr = previous_smoothed_tr
        smoothed_plus = smoothed_plus - smoothed_plus / period + plus_dm[index]
        smoothed_minus = smoothed_minus - smoothed_minus / period + minus_dm[index]
        plus_di = smoothed_plus * Decimal("100") / smoothed_tr if smoothed_tr > 0 else Decimal("0")
        minus_di = smoothed_minus * Decimal("100") / smoothed_tr if smoothed_tr > 0 else Decimal("0")
        di_sum = plus_di + minus_di
        dx_values.append(
            abs(plus_di - minus_di) * Decimal("100") / di_sum
            if di_sum > 0 else Decimal("0")
        )
    if len(dx_values) < period:
        raise ValueError("insufficient bars for ADX warm-up")
    adx = _mean(dx_values[:period])
    for dx in dx_values[period:]:
        adx = (adx * Decimal(period - 1) + dx) / Decimal(period)

    atr = smoothed_tr / Decimal(period)
    net_move = abs(window[-1].close - window[0].close)
    path_length = sum(
        (abs(right.close - left.close) for left, right in zip(window, window[1:], strict=False)),
        Decimal("0"),
    )
    efficiency = net_move / path_length if path_length > 0 else Decimal("0")
    atr_fraction = atr / window[-1].close

    prior_atr = prior_smoothed_tr / Decimal(period)
    expansion = atr / prior_atr if prior_atr > 0 else Decimal("0")

    prior_high = max(bar.high for bar in bars[-(thresholds.lookback + 1):-1])
    prior_low = min(bar.low for bar in bars[-(thresholds.lookback + 1):-1])
    breakout = (
        window[-1].close > prior_high or window[-1].close < prior_low
    ) and expansion >= thresholds.breakout_atr_expansion_ratio

    evidence: list[str] = [
        f"ADX={adx:.4f}",
        f"EFFICIENCY={efficiency:.4f}",
        f"ATR_FRACTION={atr_fraction:.6f}",
        f"ATR_EXPANSION={expansion:.4f}",
    ]
    if atr_fraction >= thresholds.high_volatility_atr_fraction:
        regime = MarketRegime.HIGH_VOLATILITY
        evidence.append("ATR_FRACTION_ABOVE_CONFIGURED_HIGH_VOLATILITY_THRESHOLD")
    elif breakout:
        regime = MarketRegime.BREAKOUT
        evidence.append("CLOSE_OUTSIDE_PRIOR_RANGE_WITH_ATR_EXPANSION")
    elif adx >= thresholds.trending_adx and efficiency >= thresholds.trending_efficiency:
        regime = MarketRegime.TRENDING
        evidence.append("DIRECTIONAL_STRENGTH_AND_EFFICIENCY_CONFIRMED")
    elif adx <= thresholds.ranging_adx and efficiency < thresholds.trending_efficiency:
        regime = MarketRegime.RANGING
        evidence.append("LOW_DIRECTIONAL_STRENGTH_AND_LOW_EFFICIENCY")
    elif thresholds.ranging_adx < adx < thresholds.trending_adx:
        regime = MarketRegime.TRANSITION
        evidence.append("DIRECTIONAL_STRENGTH_IN_TRANSITION_BAND")
    else:
        regime = MarketRegime.UNCERTAIN
        evidence.append("REGIME_EVIDENCE_CONFLICT_OR_INSUFFICIENT")
    return MarketRegimeReport(
        symbol, timeframe.value, regime, len(bars), adx, efficiency,
        atr_fraction, expansion, tuple(evidence), datetime.now(timezone.utc),
    )
