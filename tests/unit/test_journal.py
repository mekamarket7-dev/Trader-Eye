from datetime import datetime

import pytest
from trader_eye_persistence.sqlite_journal import JournalIntegrityError, SQLiteEventJournal


def test_journal_appends_and_verifies_hash_chain(tmp_path) -> None:
    path = tmp_path / "agent.sqlite3"
    with SQLiteEventJournal(path) as journal:
        first = journal.append("AGENT_STARTED", {"mode": "READ_ONLY"})
        second = journal.append("SNAPSHOT", {"positions": 2})
        assert first.sequence == 1
        assert second.sequence == 2
        assert second.previous_hash == first.event_hash
        assert journal.verify_integrity() == 2
        assert journal.latest_event("SNAPSHOT") == second
        assert journal.read_events()[0] == first


def test_journal_rejects_naive_timestamps(tmp_path) -> None:
    with SQLiteEventJournal(tmp_path / "agent.sqlite3") as journal:
        with pytest.raises(ValueError):
            journal.append("BAD_TIME", {}, datetime.now())


def test_journal_detects_payload_tampering(tmp_path) -> None:
    with SQLiteEventJournal(tmp_path / "agent.sqlite3") as journal:
        journal.append("SNAPSHOT", {"balance": "100.00"})
        journal._connection.execute(
            "UPDATE journal_events SET payload_json = ? WHERE sequence = 1",
            ('{"balance":"999999.00"}',),
        )
        with pytest.raises(JournalIntegrityError):
            journal.verify_integrity()
