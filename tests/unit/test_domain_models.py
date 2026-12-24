from datetime import datetime, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.models import AccountSnapshot, QuoteSnapshot, SymbolSpec


def test_account_snapshot_requires_utc_and_non_negative_amounts() -> None:
    AccountSnapshot(
        12345, "Demo", "USD", Decimal("1000"), Decimal("1000"),
        Decimal("0"), Decimal("1000"), 100, datetime.now(timezone.utc)
    )
    with pytest.raises(ValueError):
        AccountSnapshot(
            12345, "Demo", "USD", Decimal("-1"), Decimal("1000"),
            Decimal("0"), Decimal("1000"), 100, datetime.now(timezone.utc)
        )


def test_quote_rejects_crossed_prices() -> None:
    with pytest.raises(ValueError):
        QuoteSnapshot("EURUSD", Decimal("1.2"), Decimal("1.1"), 1, datetime.now(timezone.utc))


def test_symbol_spec_rejects_inconsistent_volume_limits() -> None:
    with pytest.raises(ValueError):
        SymbolSpec(
            "EURUSD", 5, Decimal("0.00001"), Decimal("0.00001"), Decimal("1"),
            Decimal("100000"), Decimal("0.1"), Decimal("0.01"), Decimal("0.01"),
            1, datetime.now(timezone.utc)
        )
