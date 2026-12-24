from datetime import datetime, timezone
from decimal import Decimal

from trader_eye_agent.runtime import ReadOnlyAgentRuntime
from trader_eye_domain.models import (
    AccountSnapshot,
    OrderSnapshot,
    PositionSnapshot,
    QuoteSnapshot,
    SymbolSpec,
    SystemState,
)
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal


class FakeBroker:
    def __init__(self) -> None:
        self.closed = False
        self.spec_symbols = []
        self.quote_symbols = []
        self.fail_deal_history = False
        self.current_orders = ()
        self.current_positions = (
            PositionSnapshot(
                10, "EURUSD", "BUY", Decimal("0.1"), Decimal("1.1"), Decimal("1.09"),
                Decimal("1.12"), Decimal("2"), datetime.now(timezone.utc)
            ),
        )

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
        self.spec_symbols.append(symbol)
        return SymbolSpec(
            symbol, 5, Decimal("0.00001"), Decimal("0.00001"), Decimal("1"),
            Decimal("100000"), Decimal("0.01"), Decimal("100"), Decimal("0.01"),
            1, datetime.now(timezone.utc)
        )

    def quote(self, symbol):
        self.quote_symbols.append(symbol)
        return QuoteSnapshot(
            symbol, Decimal("1.1"), Decimal("1.1002"),
            int(datetime.now(timezone.utc).timestamp() * 1000), datetime.now(timezone.utc)
        )

    def positions(self):
        return self.current_positions

    def orders(self):
        return self.current_orders

    def history_orders(self, start_utc, end_utc):
        return ()

    def history_deals(self, start_utc, end_utc):
        if self.fail_deal_history:
            raise RuntimeError("history unavailable")
        return ()

    def close(self) -> None:
        self.closed = True


def test_runtime_captures_read_only_snapshot_and_closes_broker(tmp_path) -> None:
    broker = FakeBroker()
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        snapshot = runtime.capture_once()
        assert runtime.state is SystemState.READY_READ_ONLY
        assert len(snapshot["positions"]) == 1
        assert snapshot["reconciliation"]["baseline_available"] is False
        assert snapshot["history_complete"] is False
        assert snapshot["positions_complete"] is True
        assert snapshot["broker_reconciliation"]["status"] == "SAFE_HOLD"
        assert snapshot["deals"] == []
        assert broker.closed
        assert journal.verify_integrity() == 6


def test_runtime_reconciles_successive_snapshots_from_durable_journal(tmp_path) -> None:
    broker = FakeBroker()
    path = tmp_path / "journal.sqlite3"
    with SQLiteEventJournal(path) as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        first = runtime.capture_once()
        assert first["reconciliation"]["baseline_available"] is False

    broker.closed = False
    broker.current_positions = ()
    with SQLiteEventJournal(path) as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        second = runtime.capture_once()
        assert second["reconciliation"]["baseline_available"] is True
        assert second["reconciliation"]["changes"][0]["code"] == "CLOSED_OR_NO_LONGER_OBSERVED"
        assert journal.verify_integrity() == 12


def test_runtime_adds_all_open_position_symbols_to_quote_and_spec_capture(tmp_path) -> None:
    broker = FakeBroker()
    broker.current_positions = (
        PositionSnapshot(
            22, "XAUUSD", "SELL", Decimal("0.1"), Decimal("2000"), Decimal("2010"),
            Decimal("1980"), Decimal("1"), datetime.now(timezone.utc)
        ),
    )
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        snapshot = runtime.capture_once()
        assert set(snapshot["symbols"]) == {"EURUSD", "XAUUSD"}
        assert set(snapshot["quotes"]) == {"EURUSD", "XAUUSD"}
        assert "XAUUSD" in broker.spec_symbols
        assert "XAUUSD" in broker.quote_symbols


def test_history_api_failure_does_not_discard_valid_current_positions(tmp_path) -> None:
    broker = FakeBroker()
    broker.fail_deal_history = True
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        snapshot = runtime.capture_once()
        assert len(snapshot["positions"]) == 1
        assert snapshot["positions_complete"] is True
        assert snapshot["history_complete"] is False
        assert snapshot["history_errors"]["deals"] == "RuntimeError"


def test_runtime_adds_pending_order_symbols_to_quote_and_spec_capture(tmp_path) -> None:
    broker = FakeBroker()
    broker.current_positions = ()
    broker.current_orders = (
        OrderSnapshot(
            77, "XAGUSD", "BUY_LIMIT", Decimal("0.1"), Decimal("0.1"),
            Decimal("30"), Decimal("29"), Decimal("31"), datetime.now(timezone.utc)
        ),
    )
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        snapshot = runtime.capture_once()
        assert set(snapshot["symbols"]) == {"EURUSD", "XAGUSD"}
        assert set(snapshot["quotes"]) == {"EURUSD", "XAGUSD"}
        assert "XAGUSD" in broker.spec_symbols
        assert "XAGUSD" in broker.quote_symbols
