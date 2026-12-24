from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_domain.fibonacci import FibonacciDirection, analyze_fibonacci
from trader_eye_domain.market_data import BarTimeframe, OHLCBar


def bars():
    start = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
    values = [
        ("10", "11", "9", "10"),
        ("10", "12", "9.5", "11"),
        ("11", "15", "10", "14"),
        ("14", "14.5", "11", "12"),
        ("12", "13", "8", "9"),
        ("9", "12", "8.5", "11"),
        ("11", "13", "10", "12"),
    ]
    return tuple(
        OHLCBar(
            "EURUSD", BarTimeframe.M5, start + timedelta(minutes=5 * i),
            *(Decimal(value) for value in row), 10, 2, 0,
            start + timedelta(minutes=5 * (i + 1)),
        )
        for i, row in enumerate(values)
    )


def test_fibonacci_uses_latest_confirmed_impulse_and_is_context_only():
    report = analyze_fibonacci(bars())
    assert report.direction is FibonacciDirection.BEARISH_IMPULSE
    assert report.impulse_start.kind == "HIGH"
    assert report.impulse_end.kind == "LOW"
    assert report.impulse_range == Decimal("7")
    assert report.retracements[2].price == Decimal("11.5")
    assert report.extensions[0].price == Decimal("6.096")
    assert report.decision_role == "CONTEXT_ONLY"


def test_fibonacci_rejects_invalid_ratio_and_insufficient_history():
    import pytest

    with pytest.raises(ValueError, match="outside"):
        analyze_fibonacci(bars(), retracement_ratios=(Decimal("1.2"),))
    with pytest.raises(ValueError, match="insufficient"):
        analyze_fibonacci(bars()[:4])
