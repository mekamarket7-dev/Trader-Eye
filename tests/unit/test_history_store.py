from datetime import datetime, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.history import DealSnapshot, HistoricalOrderSnapshot
from trader_eye_persistence.history_store import (
    BrokerHistoryConflict,
    SQLiteBrokerHistoryStore,
)


def _order(state: str = "4") -> HistoricalOrderSnapshot:
    return HistoricalOrderSnapshot(
        ticket=100, position_id=200, symbol="EURUSD", order_type="2", state=state,
        volume_initial=Decimal("0.10"), volume_current=Decimal("0"),
        price_open=Decimal("1.1000"), price_current=Decimal("1.1000"),
        stop_loss=Decimal("1.0900"), take_profit=Decimal("1.1200"),
        setup_at_utc=datetime(2026, 12, 24, tzinfo=timezone.utc),
        done_at_utc=datetime(2026, 12, 24, tzinfo=timezone.utc),
        setup_time_msc=1000, done_time_msc=2000,
    )


def _deal(ticket: int = 300) -> DealSnapshot:
    return DealSnapshot(
        ticket=ticket, order_ticket=100, position_id=200, symbol="EURUSD",
        deal_type="1", entry_type="1", volume=Decimal("0.10"),
        price=Decimal("1.1000"), commission=Decimal("-0.07"),
        swap=Decimal("-0.01"), profit=Decimal("2.50"), fee=Decimal("0"),
        time_utc=datetime(2026, 12, 24, tzinfo=timezone.utc),
        time_msc=3000, magic=7, reason=0,
    )


def test_history_sync_is_idempotent_and_account_scoped(tmp_path):
    with SQLiteBrokerHistoryStore(tmp_path / "history.sqlite3") as store:
        first = store.sync("broker|server|123", (_order(),), (_deal(),))
        second = store.sync("broker|server|123", (_order(),), (_deal(),))
        other = store.sync("broker|server|456", (_order(),), (_deal(),))
        assert (first.orders_inserted, first.deals_inserted) == (1, 1)
        assert (second.orders_inserted, second.deals_unchanged) == (0, 1)
        assert (other.orders_inserted, other.deals_inserted) == (1, 1)
        assert len(store.orders("broker|server|123")) == 1
        assert len(store.deals("broker|server|123")) == 1


def test_changed_historical_order_retains_new_observation(tmp_path):
    with SQLiteBrokerHistoryStore(tmp_path / "history.sqlite3") as store:
        store.sync("account-a", (_order(),), ())
        changed = store.sync("account-a", (_order(state="5"),), ())
        assert changed.orders_changed == 1
        assert store.orders("account-a")[0]["state"] == "5"
        observations = store.order_observations("account-a", 100)
        assert len(observations) == 1
        assert observations[0]["state"] == "5"


def test_conflicting_immutable_deal_rolls_back_entire_sync(tmp_path):
    with SQLiteBrokerHistoryStore(tmp_path / "history.sqlite3") as store:
        store.sync("account-a", (_order(),), (_deal(),))
        changed_deal = DealSnapshot(
            **{
                **_deal().__dict__,
                "profit": Decimal("99"),
            }
        )
        with pytest.raises(BrokerHistoryConflict):
            store.sync("account-a", (_order(state="5"),), (changed_deal,))
        assert store.orders("account-a")[0]["state"] == "4"
        assert store.deals("account-a")[0]["profit"] == "2.50"


def test_conflicting_duplicate_ticket_in_same_response_is_rejected(tmp_path):
    with SQLiteBrokerHistoryStore(tmp_path / "history.sqlite3") as store:
        with pytest.raises(BrokerHistoryConflict):
            store.sync("account-a", (), (_deal(), _deal().__class__(
                **{**_deal().__dict__, "profit": Decimal("3")}
            )))
