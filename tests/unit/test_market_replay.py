from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.replay import replay_bars
from trader_eye_persistence.bar_store import BarHistoryConflict, SQLiteOHLCBarStore


def bar(opened: datetime, *, close: str = "1.1005", captured: datetime | None = None) -> OHLCBar:
    now = captured or opened + timedelta(minutes=6)
    return OHLCBar(
        symbol="EURUSD", timeframe=BarTimeframe.M5, open_time_utc=opened,
        open=Decimal("1.1000"), high=Decimal("1.1010"), low=Decimal("1.0990"),
        close=Decimal(close), tick_volume=120, spread_points=12, real_volume=0,
        captured_at_utc=now,
    )


def test_bar_contract_rejects_invalid_ohlc_and_naive_timestamps():
    opened = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="high"):
        OHLCBar(
            "EURUSD", BarTimeframe.M5, opened, Decimal("1.1"), Decimal("1.0"),
            Decimal("1.09"), Decimal("1.1"), 10, 1, 0, opened + timedelta(minutes=6),
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        OHLCBar(
            "EURUSD", BarTimeframe.M5, opened.replace(tzinfo=None), Decimal("1.1"),
            Decimal("1.11"), Decimal("1.09"), Decimal("1.1"), 10, 1, 0,
            opened + timedelta(minutes=6),
        )


def test_store_is_idempotent_and_loads_chronologically(tmp_path):
    opened = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    first, second = bar(opened), bar(opened + timedelta(minutes=5))
    with SQLiteOHLCBarStore(tmp_path / "bars.sqlite3") as store:
        assert store.sync("Demo|123", (second, first)) == {
            "received": 2, "inserted": 2, "unchanged": 0,
        }
        assert store.sync("Demo|123", (first,))["unchanged"] == 1
        observed_again = bar(
            opened, captured=opened + timedelta(minutes=7),
        )
        assert store.sync("Demo|123", (observed_again,))["unchanged"] == 1
        loaded = store.load(
            "Demo|123", "EURUSD", BarTimeframe.M5,
            opened - timedelta(minutes=1), opened + timedelta(minutes=20),
        )
        assert [item.open_time_utc for item in loaded] == [
            opened, opened + timedelta(minutes=5),
        ]


def test_store_rejects_broker_revision_of_immutable_closed_bar(tmp_path):
    opened = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    with SQLiteOHLCBarStore(tmp_path / "bars.sqlite3") as store:
        store.sync("Demo|123", (bar(opened),))
        with pytest.raises(BarHistoryConflict, match="immutable closed bar changed"):
            store.sync("Demo|123", (bar(opened, close="1.1008"),))


def test_store_rejects_forming_bar(tmp_path):
    opened = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    forming = bar(opened, captured=opened + timedelta(minutes=2))
    with SQLiteOHLCBarStore(tmp_path / "bars.sqlite3") as store:
        with pytest.raises(ValueError, match="only closed bars"):
            store.sync("Demo|123", (forming,))


def test_replay_is_chronological_and_never_exposes_future_bars():
    opened = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    rows = (bar(opened), bar(opened + timedelta(minutes=5)),
            bar(opened + timedelta(minutes=15)))
    frames = replay_bars(rows, lookback=2)
    assert frames[1].prior_bars == (rows[0],)
    assert frames[1].bar == rows[1]
    assert frames[1].prior_bars[-1].open_time_utc < frames[1].bar.open_time_utc
    assert frames[2].gap_before is not None
    assert frames[2].gap_before.missing_intervals == 1
    assert frames[2].gap_before.classification == "UNCLASSIFIED_SESSION_GAP"


def test_replay_rejects_duplicates_out_of_order_and_mixed_series():
    opened = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    first, second = bar(opened), bar(opened + timedelta(minutes=5))
    with pytest.raises(ValueError, match="strictly chronological"):
        replay_bars((first, first))
    with pytest.raises(ValueError, match="strictly chronological"):
        replay_bars((second, first))



def test_replay_rejects_bar_timestamp_off_timeframe_grid():
    opened = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    first = bar(opened)
    second = bar(opened + timedelta(minutes=6))
    with pytest.raises(ValueError, match="not aligned"):
        replay_bars((first, second))
