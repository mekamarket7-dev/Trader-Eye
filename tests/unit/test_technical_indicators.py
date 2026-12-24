from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.technical import calculate_technical_indicators


def bars(count=80):
    start = datetime(2026, 12, 24, tzinfo=timezone.utc)
    result = []
    price = Decimal("1.1000")
    for index in range(count):
        opened = start + timedelta(minutes=5 * index)
        close = price + (Decimal("0.0002") if index % 3 else Decimal("-0.0001"))
        result.append(OHLCBar(
            "EURUSD", BarTimeframe.M5, opened,
            price, max(price, close) + Decimal("0.0003"),
            min(price, close) - Decimal("0.0003"), close,
            100, 10, 0, opened + timedelta(minutes=5),
        ))
        price = close
    return tuple(result)


def test_technical_indicator_pack_returns_finite_values():
    report = calculate_technical_indicators(bars())
    assert report.bars_used == 80
    assert Decimal("0") <= report.rsi <= Decimal("100")
    assert report.atr > 0
    assert report.bollinger_upper > report.bollinger_middle > report.bollinger_lower
    assert report.macd_histogram == report.macd - report.macd_signal
    assert report.stochastic_k is not None
    assert Decimal("0") <= report.stochastic_k <= Decimal("100")


def test_technical_indicators_reject_insufficient_and_mixed_series():
    with pytest.raises(ValueError, match="insufficient bars"):
        calculate_technical_indicators(bars(10))
    mixed = list(bars())
    last = mixed[-1]
    mixed[-1] = OHLCBar(
        "GBPUSD", BarTimeframe.M5, last.open_time_utc,
        last.open, last.high, last.low, last.close,
        100, 10, 0, last.captured_at_utc,
    )
    with pytest.raises(ValueError, match="one symbol"):
        calculate_technical_indicators(mixed)


def test_technical_indicators_validate_macd_and_periods():
    with pytest.raises(ValueError, match="macd_fast"):
        calculate_technical_indicators(bars(), macd_fast=26, macd_slow=12)
    with pytest.raises(ValueError, match="periods"):
        calculate_technical_indicators(bars(), rsi_period=1)
