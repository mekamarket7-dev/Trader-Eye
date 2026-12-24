from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_domain.elliott import ElliottCountStatus, analyze_elliott_impulse
from trader_eye_domain.market_data import BarTimeframe, OHLCBar


def fixture_bars():
    start = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
    values = [
        ("10", "11", "10", "10.5"),
        ("10.5", "15", "10.2", "14"),
        ("14", "14.5", "9", "13"),
        ("13", "18", "12.5", "17"),
        ("17", "17.5", "10", "16"),
        ("19", "20", "18.8", "19.5"),
        ("19", "19.5", "18.5", "19"),
        ("19.5", "22", "21", "21.5"),
        ("21", "21.5", "20.5", "21"),
        ("21", "24", "21", "23"),
        ("23", "23.5", "22", "22.5"),
    ]
    return tuple(
        OHLCBar(
            "EURUSD", BarTimeframe.M5, start + timedelta(minutes=5 * i),
            *(Decimal(value) for value in row), 10, 2, 0,
            start + timedelta(minutes=5 * (i + 1)),
        )
        for i, row in enumerate(values)
    )


def test_elliott_engine_returns_only_rule_checked_provisional_or_wait():
    report = analyze_elliott_impulse(fixture_bars(), left_bars=1, right_bars=1)
    assert report.status is ElliottCountStatus.PROVISIONAL
    assert report.direction == "BULLISH"
    candidate = report.candidates[0]
    assert candidate.wave_three_is_not_shortest is True
    assert candidate.wave_four_non_overlap is True
    assert candidate.wave_two_within_origin is True
    assert report.confidence_status == "NOT_CALIBRATED"
    assert report.decision_role == "CONTEXT_ONLY"
