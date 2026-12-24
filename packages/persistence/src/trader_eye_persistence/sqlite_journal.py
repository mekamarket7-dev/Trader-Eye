"""SQLite WAL-backed append-only hash-chained event journal."""

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

GENESIS_HASH = "0" * 64


class JournalIntegrityError(RuntimeError):
    """Raised when the event journal hash chain is broken."""


@dataclass(frozen=True, slots=True)
class JournalRecord:
    sequence: int
    event_id: UUID
    event_type: str
    occurred_at_utc: datetime
    payload: dict[str, Any]
    previous_hash: str
    event_hash: str


class SQLiteEventJournal:
    """Append-only local journal; callers must not treat it as broker truth."""

    def __init__(self, database_path: str | Path) -> None:
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(
            self.path, timeout=10.0, isolation_level=None, check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA synchronous=FULL")
        self._connection.execute("PRAGMA foreign_keys=ON")
        self._connection.execute("PRAGMA busy_timeout=10000")
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS journal_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                event_type TEXT NOT NULL,
                occurred_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL UNIQUE
            )
            """
        )
        self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_journal_event_type ON journal_events(event_type)"
        )

    @staticmethod
    def _canonical_payload(payload: dict[str, Any]) -> str:
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )

    @staticmethod
    def _hash(
        sequence: int,
        event_id: str,
        event_type: str,
        occurred_at_utc: str,
        payload_json: str,
        previous_hash: str,
    ) -> str:
        canonical = json.dumps(
            [sequence, event_id, event_type, occurred_at_utc, payload_json, previous_hash],
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _record(row: sqlite3.Row) -> JournalRecord:
        timestamp = datetime.fromisoformat(str(row["occurred_at_utc"]))
        return JournalRecord(
            sequence=int(row["sequence"]),
            event_id=UUID(str(row["event_id"])),
            event_type=str(row["event_type"]),
            occurred_at_utc=timestamp,
            payload=json.loads(str(row["payload_json"])),
            previous_hash=str(row["previous_hash"]),
            event_hash=str(row["event_hash"]),
        )

    def append(
        self,
        event_type: str,
        payload: dict[str, Any],
        occurred_at_utc: datetime | None = None,
        event_id: UUID | None = None,
    ) -> JournalRecord:
        if not event_type.strip():
            raise ValueError("event_type must not be empty")
        timestamp = occurred_at_utc or datetime.now(timezone.utc)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("occurred_at_utc must be timezone-aware")
        if timestamp.utcoffset() != timezone.utc.utcoffset(timestamp):
            raise ValueError("occurred_at_utc must be UTC")
        timestamp_text = timestamp.isoformat()
        payload_text = self._canonical_payload(payload)
        identifier = str(event_id or uuid4())

        self._connection.execute("BEGIN IMMEDIATE")
        try:
            last = self._connection.execute(
                "SELECT sequence, event_hash FROM journal_events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            sequence = 1 if last is None else int(last["sequence"]) + 1
            previous_hash = GENESIS_HASH if last is None else str(last["event_hash"])
            event_hash = self._hash(
                sequence, identifier, event_type, timestamp_text, payload_text, previous_hash
            )
            self._connection.execute(
                """
                INSERT INTO journal_events
                (sequence, event_id, event_type, occurred_at_utc, payload_json, previous_hash, event_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sequence, identifier, event_type, timestamp_text, payload_text,
                    previous_hash, event_hash,
                ),
            )
            self._connection.execute("COMMIT")
        except Exception:
            self._connection.execute("ROLLBACK")
            raise

        return JournalRecord(
            sequence, UUID(identifier), event_type, timestamp, json.loads(payload_text),
            previous_hash, event_hash,
        )

    def read_events(
        self, event_type: str | None = None, limit: int = 1000
    ) -> tuple[JournalRecord, ...]:
        if limit <= 0 or limit > 100_000:
            raise ValueError("limit must be between 1 and 100000")
        if event_type is None:
            rows = self._connection.execute(
                "SELECT * FROM journal_events ORDER BY sequence DESC LIMIT ?", (limit,)
            ).fetchall()
        else:
            if not event_type.strip():
                raise ValueError("event_type must not be empty")
            rows = self._connection.execute(
                "SELECT * FROM journal_events WHERE event_type = ? "
                "ORDER BY sequence DESC LIMIT ?",
                (event_type, limit),
            ).fetchall()
        return tuple(self._record(row) for row in reversed(rows))

    def latest_event(self, event_type: str) -> JournalRecord | None:
        if not event_type.strip():
            raise ValueError("event_type must not be empty")
        row = self._connection.execute(
            "SELECT * FROM journal_events WHERE event_type = ? "
            "ORDER BY sequence DESC LIMIT 1",
            (event_type,),
        ).fetchone()
        return None if row is None else self._record(row)

    def verify_integrity(self) -> int:
        rows = self._connection.execute(
            "SELECT * FROM journal_events ORDER BY sequence ASC"
        ).fetchall()
        previous_hash = GENESIS_HASH
        expected_sequence = 1
        for row in rows:
            if int(row["sequence"]) != expected_sequence:
                raise JournalIntegrityError("journal sequence gap detected")
            if row["previous_hash"] != previous_hash:
                raise JournalIntegrityError(f"previous hash mismatch at sequence {expected_sequence}")
            expected_hash = self._hash(
                expected_sequence,
                row["event_id"],
                row["event_type"],
                row["occurred_at_utc"],
                row["payload_json"],
                previous_hash,
            )
            if row["event_hash"] != expected_hash:
                raise JournalIntegrityError(f"event hash mismatch at sequence {expected_sequence}")
            previous_hash = expected_hash
            expected_sequence += 1
        return len(rows)

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> "SQLiteEventJournal":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
