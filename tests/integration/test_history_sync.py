from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_agent.history_sync import BrokerHistorySync
from trader_eye_domain.history import DealSnapshot, HistoricalOrderSnapshot
from trader_eye_domain.models import AccountSnapshot
from trader_eye_persistence.history_store import SQLiteBrokerHistoryStore
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal


class HistoryBroker:
    def __init__(self):
        self.closed = False
        self.connect_count = 0

    def connect(self):
        self.connect_count += 1

    def is_connected(self):
        return True

    def account_snapshot(self):
        return AccountSnapshot(
            123456, "Broker-Demo", "USD", Decimal("1000"), Decimal("1000"),
            Decimal("0"), Decimal("1000"), 100, datetime.now(timezone.utc)
        )

    def history_orders(self, start_utc, end_utc):
        return (
            HistoricalOrderSnapshot(
                ticket=10, position_id=20, symbol="EURUSD", order_type="2", state="4",
                volume_initial=Decimal("0.1"), volume_current=Decimal("0"),
                price_open=Decimal("1.1"), price_current=Decimal("1.1"),
                stop_loss=Decimal("1.09"), take_profit=Decimal("1.12"),
                setup_at_utc=start_utc, done_at_utc=end_utc,
                setup_time_msc=1000, done_time_msc=2000,
            ),
        )

    def history_deals(self, start_utc, end_utc):
        return (
            DealSnapshot(
                ticket=30, order_ticket=10, position_id=20, symbol="EURUSD",
                deal_type="1", entry_type="0", volume=Decimal("0.1"),
                price=Decimal("1.1"), commission=Decimal("-0.05"),
                swap=Decimal("0"), profit=Decimal("0"), fee=Decimal("0"),
                time_utc=end_utc, time_msc=2000, magic=0, reason=0,
            ),
        )

    def close(self):
        self.closed = True


def test_history_sync_connects_persists_journals_and_closes(tmp_path):
    broker = HistoryBroker()
    with (
        SQLiteBrokerHistoryStore(tmp_path / "history.sqlite3") as store,
        SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal,
    ):
        service = BrokerHistorySync(broker, store, journal)
        end = datetime.now(timezone.utc)
        result = service.sync_once(end - timedelta(days=1), end)
        assert result.orders_inserted == 1
        assert result.deals_inserted == 1
        assert broker.connect_count == 1
        assert broker.closed
        assert len(store.deals("Broker-Demo|123456")) == 1
        event = journal.latest_event("BROKER_HISTORY_SYNC")
        assert event is not None
        assert event.payload["coverage"] == "REQUESTED_RANGE_ONLY"
        assert event.payload["empty_result_is_not_proof_of_no_execution"] is True


def test_empty_history_is_recorded_as_empty_not_as_broker_rejection(tmp_path):
    broker = HistoryBroker()
    broker.history_orders = lambda start, end: ()
    broker.history_deals = lambda start, end: ()
    with (
        SQLiteBrokerHistoryStore(tmp_path / "history.sqlite3") as store,
        SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal,
    ):
        service = BrokerHistorySync(broker, store, journal)
        end = datetime.now(timezone.utc)
        result = service.sync_once(end - timedelta(days=1), end)
        assert result.orders_seen == 0
        assert result.deals_seen == 0
        assert journal.latest_event("BROKER_HISTORY_SYNC") is not None
        assert journal.latest_event("BROKER_HISTORY_SYNC_FAILED") is None
