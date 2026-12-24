from datetime import datetime, timezone
from decimal import Decimal

import pytest
from trader_eye_domain.models import PositionSnapshot
from trader_eye_reconciliation import PositionChangeCode, reconcile_positions


def position(ticket: int, volume: str = "0.1", sl: str = "1.09") -> PositionSnapshot:
    return PositionSnapshot(
        ticket, "EURUSD", "BUY", Decimal(volume), Decimal("1.1"), Decimal(sl),
        Decimal("1.12"), Decimal("0"), datetime.now(timezone.utc)
    )


def test_first_snapshot_is_baseline_not_misreported_as_consistent() -> None:
    report = reconcile_positions(None, [position(1)])
    assert not report.baseline_available
    assert not report.is_consistent


def test_reconciliation_detects_new_closed_and_changed_positions() -> None:
    previous = [position(1), position(2)]
    current = [position(1, volume="0.2", sl="1.095"), position(3)]
    report = reconcile_positions(previous, current)
    codes = [change.code for change in report.changes]
    assert codes.count(PositionChangeCode.CLOSED_OR_NO_LONGER_OBSERVED) == 1
    assert codes.count(PositionChangeCode.OPENED_OR_NEWLY_OBSERVED) == 1
    assert codes.count(PositionChangeCode.VOLUME_CHANGED) == 1
    assert codes.count(PositionChangeCode.PROTECTION_CHANGED) == 1


def test_reconciliation_rejects_duplicate_tickets() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        reconcile_positions([position(1), position(1)], [])
