from datetime import datetime, timezone
from decimal import Decimal

from trader_eye_domain.models import PositionSnapshot, QuoteSnapshot
from trader_eye_position_management import PositionAlertCode, observe_positions


def test_observer_detects_missing_protection_and_uses_side_aware_mark() -> None:
    now = datetime.now(timezone.utc)
    position = PositionSnapshot(
        41, "EURUSD", "BUY", Decimal("0.1"), Decimal("1.1"), Decimal("0"),
        Decimal("0"), Decimal("2.5"), now
    )
    quote = QuoteSnapshot("EURUSD", Decimal("1.105"), Decimal("1.1052"), 123456, now)

    result = observe_positions([position], {"EURUSD": quote})

    assert len(result) == 1
    assert result[0].mark_price == Decimal("1.105")
    assert {alert.code for alert in result[0].alerts} == {
        PositionAlertCode.MISSING_STOP_LOSS,
        PositionAlertCode.MISSING_TAKE_PROFIT,
    }


def test_observer_does_not_fabricate_quote_when_missing() -> None:
    now = datetime.now(timezone.utc)
    position = PositionSnapshot(
        42, "GBPUSD", "SELL", Decimal("0.2"), Decimal("1.25"), Decimal("1.26"),
        Decimal("1.23"), Decimal("-1.0"), now
    )
    result = observe_positions([position], {})
    assert result[0].mark_price is None
    assert result[0].alerts[0].code is PositionAlertCode.QUOTE_UNAVAILABLE
