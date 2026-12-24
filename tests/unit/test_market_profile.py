from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.profile import (
    assess_order_flow_availability,
    assess_volume_profile_availability,
    calculate_tpo_profile,
)


def bars():
    start = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
    values = [
        ("1.0", "1.5", "0.5", "1.2"),
        ("1.2", "2.0", "1.0", "1.8"),
        ("1.8", "2.5", "1.5", "2.2"),
    ]
    return tuple(
        OHLCBar(
            "EURUSD", BarTimeframe.M5, start + timedelta(minutes=5 * i),
            *(Decimal(value) for value in row), 100, 10, 0,
            start + timedelta(minutes=5 * (i + 1)),
        )
        for i, row in enumerate(values)
    )


def test_tpo_profile_is_explicitly_labeled_as_ohlc_range_estimate():
    report = calculate_tpo_profile(bars(), price_step=Decimal("0.5"))
    assert report.total_tpo > 0
    assert report.value_area_low <= report.point_of_control <= report.value_area_high
    assert report.data_quality == "OHLC_RANGE_ESTIMATE"
    assert "THIS_IS_NOT_TRUE_TRADE_BY_TRADE_TPO_OR_VOLUME_PROFILE" in report.limitations


def test_volume_profile_and_order_flow_fail_closed_without_per_price_feed():
    volume = assess_volume_profile_availability(bars())
    flow = assess_order_flow_availability(bid_ask_volume_by_price_available=False)
    assert volume.status == "UNAVAILABLE"
    assert volume.reason_code == "PER_PRICE_VOLUME_NOT_SUPPLIED"
    assert flow.status == "UNAVAILABLE"
    assert flow.reason_code == "BID_ASK_VOLUME_NOT_SUPPLIED"
