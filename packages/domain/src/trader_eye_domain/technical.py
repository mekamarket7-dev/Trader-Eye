"""Deterministic technical indicators computed only from closed OHLC bars."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from trader_eye_domain.market_data import OHLCBar


@dataclass(frozen=True, slots=True)
class TechnicalIndicatorReport:
    symbol: str
    timeframe: str
    bars_used: int
    sma: Decimal
    ema: Decimal
    rsi: Decimal
    macd: Decimal
    macd_signal: Decimal
    macd_histogram: Decimal
    atr: Decimal
    bollinger_middle: Decimal
    bollinger_upper: Decimal
    bollinger_lower: Decimal
    stochastic_k: Decimal | None


def _ema_series(values: Sequence[Decimal], period: int) -> tuple[Decimal, ...]:
    if not values:
        return ()
    alpha = Decimal("2") / Decimal(period + 1)
    result = [values[0]]
    for value in values[1:]:
        result.append(value * alpha + result[-1] * (Decimal("1") - alpha))
    return tuple(result)


def calculate_technical_indicators(
    bars: Sequence[OHLCBar], *, rsi_period: int = 14, atr_period: int = 14,
    macd_fast: int = 12, macd_slow: int = 26, macd_signal: int = 9,
    bollinger_period: int = 20, bollinger_deviations: Decimal = Decimal("2"),
    stochastic_period: int = 14,
) -> TechnicalIndicatorReport:
    periods = (rsi_period, atr_period, macd_fast, macd_slow, macd_signal,
               bollinger_period, stochastic_period)
    if any(type(value) is not int or value < 2 for value in periods):
        raise ValueError("indicator periods must be integers >= 2")
    if macd_fast >= macd_slow:
        raise ValueError("macd_fast must be below macd_slow")
    if not bollinger_deviations.is_finite() or bollinger_deviations <= 0:
        raise ValueError("bollinger_deviations must be finite and positive")
    if not bars:
        raise ValueError("technical indicators require OHLC bars")
    symbol, timeframe = bars[-1].symbol, bars[-1].timeframe
    previous = None
    for bar in bars:
        if (bar.symbol, bar.timeframe) != (symbol, timeframe):
            raise ValueError("indicator input must contain one symbol and timeframe")
        if previous is not None and bar.open_time_utc <= previous.open_time_utc:
            raise ValueError("indicator bars must be strictly chronological")
        previous = bar

    required = max(rsi_period + 1, atr_period + 1, macd_slow + macd_signal,
                   bollinger_period, stochastic_period)
    if len(bars) < required:
        raise ValueError(f"insufficient bars; at least {required} are required")
    closes = tuple(bar.close for bar in bars)
    changes = tuple(right - left for left, right in zip(closes, closes[1:], strict=False))

    gains = tuple(max(change, Decimal("0")) for change in changes)
    losses = tuple(max(-change, Decimal("0")) for change in changes)
    avg_gain = sum(gains[:rsi_period], Decimal("0")) / Decimal(rsi_period)
    avg_loss = sum(losses[:rsi_period], Decimal("0")) / Decimal(rsi_period)
    for gain, loss in zip(gains[rsi_period:], losses[rsi_period:], strict=True):
        avg_gain = (avg_gain * Decimal(rsi_period - 1) + gain) / Decimal(rsi_period)
        avg_loss = (avg_loss * Decimal(rsi_period - 1) + loss) / Decimal(rsi_period)
    rsi = (
        Decimal("100") if avg_loss == 0 else
        Decimal("0") if avg_gain == 0 else
        Decimal("100") - Decimal("100") / (Decimal("1") + avg_gain / avg_loss)
    )

    true_ranges = []
    for previous_bar, current in zip(bars, bars[1:], strict=False):
        true_ranges.append(max(
            current.high - current.low,
            abs(current.high - previous_bar.close),
            abs(current.low - previous_bar.close),
        ))
    atr = sum(true_ranges[:atr_period], Decimal("0")) / Decimal(atr_period)
    for value in true_ranges[atr_period:]:
        atr = (atr * Decimal(atr_period - 1) + value) / Decimal(atr_period)

    fast_ema = _ema_series(closes, macd_fast)
    slow_ema = _ema_series(closes, macd_slow)
    macd_values = tuple(fast - slow for fast, slow in zip(fast_ema, slow_ema, strict=True))
    signal_values = _ema_series(macd_values, macd_signal)
    macd = macd_values[-1]
    signal = signal_values[-1]

    bollinger_values = closes[-bollinger_period:]
    middle = sum(bollinger_values, Decimal("0")) / Decimal(bollinger_period)
    variance = sum(
        ((value - middle) ** 2 for value in bollinger_values), Decimal("0")
    ) / Decimal(bollinger_period)
    deviation = variance.sqrt()
    upper = middle + bollinger_deviations * deviation
    lower = middle - bollinger_deviations * deviation

    stochastic_bars = bars[-stochastic_period:]
    highest = max(bar.high for bar in stochastic_bars)
    lowest = min(bar.low for bar in stochastic_bars)
    stochastic = (
        (closes[-1] - lowest) * Decimal("100") / (highest - lowest)
        if highest > lowest else None
    )
    return TechnicalIndicatorReport(
        symbol, timeframe.value, len(bars),
        sum(closes[-bollinger_period:], Decimal("0")) / Decimal(bollinger_period),
        _ema_series(closes, bollinger_period)[-1],
        rsi, macd, signal, macd - signal, atr,
        middle, upper, lower, stochastic,
    )
