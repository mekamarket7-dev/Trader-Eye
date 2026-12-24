from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.price_action import (
    StructureBreak, StructureDirection, analyze_price_action, detect_confirmed_swings,
)


def make_bars(highs, lows):
    start = datetime(2026, 12, 24, tzinfo=timezone.utc)
    result = []
    for index, (high, low) in enumerate(zip(highs, lows, strict=True)):
        opened = start + timedelta(minutes=5 * index)
        result.append(OHLCBar(
            "EURUSD", BarTimeframe.M5, opened,
            Decimal("1.1000"), Decimal(str(high)), Decimal(str(low)),
            Decimal("1.1000"), 100, 10, 0, opened + timedelta(minutes=5),
        ))
    return tuple(result)


def test_swing_is_not_confirmed_until_right_side_bars_exist():
    bars = make_bars(
        ["1.1010", "1.1020", "1.1050", "1.1030", "1.1020"],
        ["1.0990", "1.0980", "1.0970", "1.0980", "1.0990"],
    )
    partial = detect_confirmed_swings(bars[:4], left_bars=2, right_bars=2)
    complete = detect_confirmed_swings(bars, left_bars=2, right_bars=2)
    assert not any(item.kind == "HIGH" for item in partial)
    swing = next(item for item in complete if item.kind == "HIGH")
    assert swing.pivot_time_utc == bars[2].open_time_utc
    assert swing.confirmed_at_utc == bars[4].close_time_utc


def test_price_action_reports_structure_without_future_bar_access():
    bars = make_bars(
        ["1.1010", "1.1040", "1.1020", "1.1060", "1.1030",
         "1.1080", "1.1040", "1.1100", "1.1050"],
        ["1.0990", "1.0980", "1.1000", "1.0990", "1.1010",
         "1.1000", "1.1020", "1.1010", "1.1030"],
    )
    report = analyze_price_action(bars, left_bars=1, right_bars=1)
    assert report.as_of_utc == bars[-1].close_time_utc
    assert all(swing.confirmed_at_utc <= report.as_of_utc for swing in report.swings)
    assert report.direction in set(StructureDirection)
    assert report.break_state in set(StructureBreak)


def test_price_action_rejects_out_of_order_and_invalid_swing_windows():
    bars = make_bars(["1.1010", "1.1020", "1.1030"], ["1.0990", "1.0980", "1.0970"])
    with pytest.raises(ValueError, match="strictly chronological"):
        detect_confirmed_swings((bars[1], bars[0]))
    with pytest.raises(ValueError, match="positive integer"):
        detect_confirmed_swings(bars, left_bars=0)
