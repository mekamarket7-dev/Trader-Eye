import json
from urllib.error import URLError

import pytest

from trader_eye_agent import cloud_client
from trader_eye_agent.cloud_client import (
    CloudSnapshotSender,
    CloudSyncError,
    SQLiteRequestSequenceStore,
)


def test_cloud_bar_cursor_is_per_agent_symbol_timeframe_and_monotonic(tmp_path):
    path = tmp_path / "sequence.sqlite3"
    with SQLiteRequestSequenceStore(path) as store:
        assert store.last_bar_cursor("agent-a", "EURUSD", "M5") is None
        store.advance_bar_cursor(
            "agent-a", "EURUSD", "M5", "2026-12-24T10:00:00+00:00"
        )
        store.advance_bar_cursor(
            "agent-a", "EURUSD", "M5", "2026-12-24T09:55:00+00:00"
        )
        store.advance_bar_cursor(
            "agent-a", "GBPUSD", "M5", "2026-12-24T09:55:00+00:00"
        )
        assert store.last_bar_cursor("agent-a", "EURUSD", "M5") == "2026-12-24T10:00:00+00:00"
        assert store.last_bar_cursor("agent-a", "GBPUSD", "M5") == "2026-12-24T09:55:00+00:00"
    with SQLiteRequestSequenceStore(path) as reopened:
        assert reopened.last_bar_cursor("agent-a", "EURUSD", "M5") == "2026-12-24T10:00:00+00:00"


class FakeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def read(self, limit):
        assert limit == 64_000
        return b'{"received":1,"inserted":1,"unchanged":0}'


def test_sender_advances_cloud_bar_cursor_only_after_acknowledgement(tmp_path, monkeypatch):
    requests = []

    class CapturingOpener:
        def open(self, request, timeout):
            requests.append(request)
            return FakeResponse()

    with SQLiteRequestSequenceStore(tmp_path / "sequence.sqlite3") as store:
        sender = CloudSnapshotSender(
            base_url="https://cloud.example",
            agent_id="agent-a",
            hmac_secret=b"market-bars-client-test-key-material-32-bytes",
            sequence_store=store,
        )
        bars = [{
            "symbol": "EURUSD",
            "timeframe": "M5",
            "open_time_utc": "2026-12-24T11:50:00+00:00",
            "open": "1.10000",
            "high": "1.10100",
            "low": "1.09900",
            "close": "1.10050",
            "tick_volume": 42,
            "spread_points": 12,
            "real_volume": 0,
            "captured_at_utc": "2026-12-24T12:00:00+00:00",
            "source": "MT5",
        }]
        monkeypatch.setattr(cloud_client, "build_opener", lambda *_args: CapturingOpener())
        first = sender.sync_market_bars(
            account={"login": 123456, "server": "Demo-Server", "currency": "USD"},
            bars=bars,
        )
        second = sender.sync_market_bars(
            account={"login": 123456, "server": "Demo-Server", "currency": "USD"},
            bars=bars,
        )
        assert first == {"received": 1, "sent": 1, "series": 1}
        assert second == {"received": 1, "sent": 0, "series": 1}
        assert len(requests) == 1
        assert requests[0].full_url == "https://cloud.example/internal/v1/mt5/bars"
        assert json.loads(requests[0].data)["bars"][0]["symbol"] == "EURUSD"
        assert store.last_bar_cursor(
            "agent-a", "EURUSD", "M5"
        ) == "2026-12-24T11:50:00+00:00"


def test_sender_does_not_advance_cloud_bar_cursor_after_transport_failure(tmp_path, monkeypatch):
    class FailingOpener:
        def open(self, request, timeout):
            raise URLError("offline")

    with SQLiteRequestSequenceStore(tmp_path / "sequence.sqlite3") as store:
        sender = CloudSnapshotSender(
            base_url="https://cloud.example",
            agent_id="agent-a",
            hmac_secret=b"market-bars-client-test-key-material-32-bytes",
            sequence_store=store,
        )
        monkeypatch.setattr(cloud_client, "build_opener", lambda *_args: FailingOpener())
        with pytest.raises(CloudSyncError, match="connection failed"):
            sender.sync_market_bars(
                account={"login": 123456, "server": "Demo-Server", "currency": "USD"},
                bars=[{
                    "symbol": "EURUSD", "timeframe": "M5",
                    "open_time_utc": "2026-12-24T11:50:00+00:00",
                    "open": "1.1", "high": "1.2", "low": "1.0", "close": "1.1",
                    "tick_volume": 42, "spread_points": 12, "real_volume": 0,
                    "captured_at_utc": "2026-12-24T12:00:00+00:00",
                }],
            )
        assert store.last_bar_cursor("agent-a", "EURUSD", "M5") is None
