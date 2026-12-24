from datetime import datetime, timezone
from decimal import Decimal

from trader_eye_agent.runtime import ReadOnlyAgentRuntime
from trader_eye_domain.models import (
    AccountSnapshot,
    PositionSnapshot,
    QuoteSnapshot,
    SymbolSpec,
    SystemState,
)
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal


class FakeBroker:
    def __init__(self) -> None:
        self.closed = False

    def connect(self) -> None:
        return None

    def is_connected(self) -> bool:
        return True

    def account_snapshot(self):
        return AccountSnapshot(
            123, "Demo", "USD", Decimal("1000"), Decimal("1000"), Decimal("0"),
            Decimal("1000"), 100, datetime.now(timezone.utc)
        )

    def symbol_spec(self, symbol):
        return SymbolSpec(
            symbol, 5, Decimal("0.00001"), Decimal("0.00001"), Decimal("1"),
            Decimal("100000"), Decimal("0.01"), Decimal("100"), Decimal("0.01"),
            1, datetime.now(timezone.utc)
        )

    def quote(self, symbol):
        return QuoteSnapshot(
            symbol, Decimal("1.1"), Decimal("1.1002"), 1, datetime.now(timezone.utc)
        )

    def positions(self):
        return (
            PositionSnapshot(
                10, "EURUSD", "BUY", Decimal("0.1"), Decimal("1.1"), Decimal("1.09"),
                Decimal("1.12"), Decimal("2"), datetime.now(timezone.utc)
            ),
        )

    def orders(self):
        return ()

    def close(self) -> None:
        self.closed = True


def test_runtime_captures_complete_read_only_snapshot_and_closes_broker(tmp_path) -> None:
    broker = FakeBroker()
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        snapshot = runtime.capture_once()
        assert runtime.state is SystemState.READY_READ_ONLY
        assert len(snapshot["positions"]) == 1
        assert broker.closed
        assert journal.verify_integrity() == 2
