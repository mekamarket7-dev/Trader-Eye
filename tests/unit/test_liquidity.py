from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_domain.liquidity import analyze_liquidity
from trader_eye_domain.market_data import BarTimeframe, OHLCBar


def bar(index, opened, high, low, closed):
    start = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
    return OHLCBar(
        "EURUSD", BarTimeframe.M5, start + timedelta(minutes=5 * index),
        Decimal(opened), Decimal(high), Decimal(low), Decimal(closed),
        100, 10, 0, start + timedelta(minutes=5 * (index + 1)),
    )


def test_liquidity_engine_detects_confirmed_sweep_and_fair_value_gap():
    bars = (
        bar(0, "1.100", "1.101", "1.099", "1.100"),
        bar(1, "1.101", "1.105", "1.100", "1.104"),
        bar(2, "1.102", "1.103", "1.102", "1.102"),
        bar(3, "1.103", "1.107", "1.102", "1.104"),
        bar(4, "1.104", "1.109", "1.103", "1.108"),
    )
    report = analyze_liquidity(
        bars, equal_tolerance=Decimal("0.0001"),
        left_bars=1, right_bars=1, atr_period=2, dealing_range_lookback=5,
    )
    assert any(item.kind == "BUY_SIDE_LIQUIDITY_SWEEP" for item in report.sweeps)
    assert any(item.direction == "BULLISH" for item in report.fair_value_gaps)
    assert report.current_location in {"PREMIUM", "DISCOUNT", "EQUILIBRIUM"}
    assert "SPOT_FX_HAS_NO_CENTRALIZED_GLOBAL_ORDER_BOOK" in report.limitations


def test_liquidity_engine_rejects_unclosed_or_mixed_series():
    import pytest

    bars = (
        bar(0, "1.100", "1.101", "1.099", "1.100"),
        bar(1, "1.101", "1.105", "1.100", "1.104"),
    )
    with pytest.raises(ValueError, match="closed bars"):
        bad = list(bars)
        last = bad[-1]
        bad[-1] = OHLCBar(
            last.symbol, last.timeframe, last.open_time_utc,
            last.open, last.high, last.low, last.close, last.tick_volume,
            last.spread_points, last.real_volume,
            last.open_time_utc + timedelta(minutes=1),
        )
        analyze_liquidity(
            bad, equal_tolerance=Decimal("0.0001"),
            left_bars=1, right_bars=1, atr_period=2,
        )
