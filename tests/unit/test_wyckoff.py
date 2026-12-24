from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.wyckoff import analyze_wyckoff


def bar(index, opened, high, low, closed):
    start = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
    return OHLCBar(
        "EURUSD", BarTimeframe.M5, start + timedelta(minutes=5 * index),
        Decimal(opened), Decimal(high), Decimal(low), Decimal(closed),
        100, 10, 0, start + timedelta(minutes=5 * (index + 1)),
    )


def test_wyckoff_engine_detects_spring_and_followup_test_candidates():
    bars = (
        bar(0, "1.102", "1.105", "1.100", "1.103"),
        bar(1, "1.103", "1.104", "1.101", "1.102"),
        bar(2, "1.102", "1.105", "1.100", "1.104"),
        bar(3, "1.104", "1.105", "1.101", "1.102"),
        bar(4, "1.102", "1.104", "1.100", "1.101"),
        bar(5, "1.101", "1.103", "1.098", "1.102"),
        bar(6, "1.102", "1.103", "1.100", "1.102"),
    )
    report = analyze_wyckoff(
        bars, breakout_tolerance=Decimal("0.0001"),
        range_lookback=5, atr_period=3,
    )
    names = {event.event for event in report.events}
    assert "SPRING" in names
    assert "TEST_AFTER_SPRING" in names
    assert report.range_status in {"TRADING_RANGE_CANDIDATE", "NO_CLEAR_TRADING_RANGE"}


def test_wyckoff_rejects_invalid_tolerance():
    import pytest

    with pytest.raises(ValueError, match="positive"):
        analyze_wyckoff(
            (bar(0, "1.102", "1.105", "1.100", "1.103"),),
            breakout_tolerance=Decimal("0"),
        )
