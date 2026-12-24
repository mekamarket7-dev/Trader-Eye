from datetime import datetime, timezone

from trader_eye_agent.cloud_client import SQLiteRequestSequenceStore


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
