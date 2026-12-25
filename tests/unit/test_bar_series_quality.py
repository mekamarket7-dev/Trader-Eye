from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_risk.bar_series_quality import evaluate_bar_series_quality


NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


def bar(opened: datetime, *, symbol="EURUSD", timeframe=BarTimeframe.M5):
    return OHLCBar(
        symbol=symbol,
        timeframe=timeframe,
        open_time_utc=opened,
        open=Decimal("1.1000"),
        high=Decimal("1.1010"),
        low=Decimal("1.0990"),
        close=Decimal("1.1005"),
        tick_volume=100,
        spread_points=20,
        real_volume=0,
        captured_at_utc=NOW,
    )


def test_complete_ordered_closed_series_is_accepted():
    first = NOW - timedelta(minutes=15)
    second = NOW - timedelta(minutes=10)
    third = NOW - timedelta(minutes=5)
    report = evaluate_bar_series_quality(
        symbol="EURUSD",
        bars=(bar(first), bar(second), bar(third)),
        expected_open_times_utc=(first, second, third),
        now_utc=NOW,
        max_latest_bar_age_seconds=300,
    )
    assert report.is_usable
    assert report.reason_codes == ()
    assert report.bar_count == 3


def test_duplicate_and_out_of_order_bars_are_rejected():
    first = NOW - timedelta(minutes=15)
    second = NOW - timedelta(minutes=10)
    report = evaluate_bar_series_quality(
        symbol="EURUSD",
        bars=(bar(second), bar(first), bar(first)),
        expected_open_times_utc=(first, second),
        now_utc=NOW,
        max_latest_bar_age_seconds=300,
    )
    assert "BAR_DUPLICATE_TIMESTAMP" in report.reason_codes
    assert "BAR_ORDER_INVALID" in report.reason_codes


def test_missing_expected_bar_is_reported_without_guessing_sessions():
    first = NOW - timedelta(minutes=15)
    missing = NOW - timedelta(minutes=10)
    last = NOW - timedelta(minutes=5)
    report = evaluate_bar_series_quality(
        symbol="EURUSD",
        bars=(bar(first), bar(last)),
        expected_open_times_utc=(first, missing, last),
        now_utc=NOW,
        max_latest_bar_age_seconds=300,
    )
    assert "EXPECTED_BARS_MISSING" in report.reason_codes
    assert report.missing_open_times_utc == (missing,)


def test_stale_latest_bar_is_rejected():
    opened = NOW - timedelta(minutes=20)
    report = evaluate_bar_series_quality(
        symbol="EURUSD",
        bars=(bar(opened),),
        expected_open_times_utc=(opened,),
        now_utc=NOW,
        max_latest_bar_age_seconds=300,
    )
    assert "LATEST_BAR_STALE" in report.reason_codes


def test_forming_bar_is_rejected():
    opened = NOW - timedelta(minutes=2)
    report = evaluate_bar_series_quality(
        symbol="EURUSD",
        bars=(bar(opened),),
        expected_open_times_utc=(opened,),
        now_utc=NOW,
        max_latest_bar_age_seconds=300,
    )
    assert "BAR_0_NOT_CLOSED" in report.reason_codes


def test_wrong_symbol_or_timeframe_is_rejected():
    opened = NOW - timedelta(minutes=15)
    report = evaluate_bar_series_quality(
        symbol="EURUSD",
        bars=(
            bar(opened, symbol="GBPUSD"),
            bar(opened + timedelta(minutes=5), timeframe=BarTimeframe.M15),
        ),
        expected_open_times_utc=(opened, opened + timedelta(minutes=5)),
        now_utc=NOW,
        max_latest_bar_age_seconds=300,
    )
    assert "BAR_SYMBOL_MISMATCH" in report.reason_codes
    assert "BAR_TIMEFRAME_MISMATCH" in report.reason_codes


def test_empty_series_fails_closed():
    report = evaluate_bar_series_quality(
        symbol="EURUSD",
        bars=(),
        expected_open_times_utc=(),
        now_utc=NOW,
        max_latest_bar_age_seconds=300,
    )
    assert not report.is_usable
    assert "BAR_SERIES_EMPTY" in report.reason_codes


def test_expected_times_must_be_ordered_and_unique():
    opened = NOW - timedelta(minutes=15)
    with pytest.raises(ValueError, match="must not contain duplicates"):
        evaluate_bar_series_quality(
            symbol="EURUSD",
            bars=(),
            expected_open_times_utc=(opened, opened),
            now_utc=NOW,
            max_latest_bar_age_seconds=300,
        )
