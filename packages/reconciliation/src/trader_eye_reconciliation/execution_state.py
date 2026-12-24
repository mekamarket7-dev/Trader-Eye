"""Durable, fail-closed execution intent state machine.

This module records intent and transitions only. It deliberately does not submit
orders to a broker. A SUBMISSION_UNKNOWN intent cannot be resubmitted; it must
be reconciled against broker orders, deals and positions first.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any


class ExecutionState(StrEnum):
    PREPARED = "PREPARED"
    SUBMISSION_SENT = "SUBMISSION_SENT"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    SUBMISSION_UNKNOWN = "SUBMISSION_UNKNOWN"
    REJECTED_BY_BROKER = "REJECTED_BY_BROKER"
    BROKER_STATE_VERIFIED = "BROKER_STATE_VERIFIED"
    POSITION_OPEN = "POSITION_OPEN"
    SAFE_HOLD = "SAFE_HOLD"


class ExecutionStateError(RuntimeError):
    """Invalid or unsafe execution state operation."""


class IdempotencyConflict(ExecutionStateError):
    """An idempotency key was reused for a different intent."""


_ALLOWED: dict[ExecutionState, frozenset[ExecutionState]] = {
    ExecutionState.PREPARED: frozenset({ExecutionState.SUBMISSION_SENT, ExecutionState.SAFE_HOLD}),
    ExecutionState.SUBMISSION_SENT: frozenset({
        ExecutionState.ACKNOWLEDGED, ExecutionState.SUBMISSION_UNKNOWN,
        ExecutionState.REJECTED_BY_BROKER, ExecutionState.SAFE_HOLD,
    }),
    ExecutionState.ACKNOWLEDGED: frozenset({
        ExecutionState.BROKER_STATE_VERIFIED, ExecutionState.SUBMISSION_UNKNOWN,
        ExecutionState.SAFE_HOLD,
    }),
    ExecutionState.SUBMISSION_UNKNOWN: frozenset({
        ExecutionState.BROKER_STATE_VERIFIED, ExecutionState.REJECTED_BY_BROKER,
        ExecutionState.SAFE_HOLD,
    }),
    ExecutionState.BROKER_STATE_VERIFIED: frozenset({
        ExecutionState.POSITION_OPEN, ExecutionState.SAFE_HOLD,
    }),
    ExecutionState.REJECTED_BY_BROKER: frozenset(),
    ExecutionState.POSITION_OPEN: frozenset(),
    ExecutionState.SAFE_HOLD: frozenset(),
}


@dataclass(frozen=True, slots=True)
class ExecutionIntent:
    idempotency_key: str
    intent_hash: str
    intent: dict[str, Any]
    state: ExecutionState
    broker_order_id: str | None
    updated_at_utc: datetime
    created_at_utc: datetime | None = None
    created_at_verified: bool = False


@dataclass(frozen=True, slots=True)
class ExecutionEvent:
    sequence: int
    idempotency_key: str
    previous_state: ExecutionState | None
    state: ExecutionState
    occurred_at_utc: datetime
    evidence: dict[str, Any]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ExecutionStateError("stored timestamp is not UTC-aware")
    return parsed


class ExecutionStateStore:
    """SQLite-backed atomic idempotency registry and append-only transition log."""

    def __init__(self, database_path: str | Path) -> None:
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("PRAGMA busy_timeout=10000")
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS execution_intents (
                idempotency_key TEXT PRIMARY KEY,
                intent_hash TEXT NOT NULL,
                intent_json TEXT NOT NULL,
                state TEXT NOT NULL,
                broker_order_id TEXT,
                updated_at_utc TEXT NOT NULL,
                created_at_utc TEXT NOT NULL,
                created_at_verified INTEGER NOT NULL DEFAULT 1 CHECK (created_at_verified IN (0, 1))
            );
            CREATE TABLE IF NOT EXISTS execution_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT NOT NULL,
                previous_state TEXT,
                state TEXT NOT NULL,
                occurred_at_utc TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                FOREIGN KEY(idempotency_key) REFERENCES execution_intents(idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_execution_events_key
                ON execution_events(idempotency_key, sequence);
        """)
        columns = {
            str(row["name"]) for row in self._db.execute("PRAGMA table_info(execution_intents)")
        }
        if "created_at_utc" not in columns:
            self._db.execute(
                "ALTER TABLE execution_intents ADD COLUMN created_at_utc TEXT NOT NULL DEFAULT ''"
            )
        if "created_at_verified" not in columns:
            self._db.execute(
                "ALTER TABLE execution_intents ADD COLUMN created_at_verified INTEGER NOT NULL DEFAULT 0"
            )
        self._db.execute(
            """
            UPDATE execution_intents
            SET created_at_utc = COALESCE(
                (
                    SELECT MIN(event.occurred_at_utc)
                    FROM execution_events AS event
                    WHERE event.idempotency_key = execution_intents.idempotency_key
                      AND event.previous_state IS NULL
                      AND event.state = 'PREPARED'
                ),
                updated_at_utc
            )
            WHERE created_at_utc = ''
            """
        )
        self._db.execute(
            """
            UPDATE execution_intents
            SET created_at_verified = 1
            WHERE created_at_verified = 0
              AND EXISTS (
                  SELECT 1 FROM execution_events AS event
                  WHERE event.idempotency_key = execution_intents.idempotency_key
                    AND event.previous_state IS NULL
                    AND event.state = 'PREPARED'
              )
            """
        )

    @staticmethod
    def _canonical(value: dict[str, Any]) -> str:
        try:
            return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("intent/evidence must be finite JSON-compatible data") from exc

    @staticmethod
    def _intent_from_row(row: sqlite3.Row) -> ExecutionIntent:
        return ExecutionIntent(
            str(row["idempotency_key"]), str(row["intent_hash"]),
            json.loads(str(row["intent_json"])), ExecutionState(str(row["state"])),
            row["broker_order_id"], _parse_time(str(row["updated_at_utc"])),
            _parse_time(str(row["created_at_utc"])) if row["created_at_utc"] else None,
            bool(row["created_at_verified"]),
        )

    def prepare(self, idempotency_key: str, intent: dict[str, Any]) -> ExecutionIntent:
        key = idempotency_key.strip()
        if not key or len(key) > 200:
            raise ValueError("idempotency_key must contain 1..200 non-whitespace characters")
        intent_json = self._canonical(intent)
        digest = hashlib.sha256(intent_json.encode("utf-8")).hexdigest()
        now = _utc_now()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT * FROM execution_intents WHERE idempotency_key=?", (key,)
                ).fetchone()
                if row is not None:
                    if row["intent_hash"] != digest:
                        raise IdempotencyConflict("idempotency key already belongs to another intent")
                    self._db.execute("COMMIT")
                    return self._intent_from_row(row)
                self._db.execute(
                    """INSERT INTO execution_intents
                    (idempotency_key,intent_hash,intent_json,state,broker_order_id,updated_at_utc,
                     created_at_utc,created_at_verified)
                    VALUES (?,?,?,?,NULL,?,?,1)""",
                    (key, digest, intent_json, ExecutionState.PREPARED.value, now, now),
                )
                self._db.execute(
                    """INSERT INTO execution_events
                    (idempotency_key,previous_state,state,occurred_at_utc,evidence_json)
                    VALUES (?,NULL,?,?,?)""",
                    (key, ExecutionState.PREPARED.value, now, "{}"),
                )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        result = self.get(key)
        if result is None:
            raise ExecutionStateError("prepared intent disappeared")
        return result

    def transition(
        self,
        idempotency_key: str,
        new_state: ExecutionState,
        evidence: dict[str, Any] | None = None,
        broker_order_id: str | None = None,
    ) -> ExecutionIntent:
        evidence_json = self._canonical(evidence or {})
        now = _utc_now()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT * FROM execution_intents WHERE idempotency_key=?",
                    (idempotency_key,),
                ).fetchone()
                if row is None:
                    raise ExecutionStateError("unknown idempotency key")
                current = ExecutionState(str(row["state"]))
                if new_state not in _ALLOWED[current]:
                    raise ExecutionStateError(f"transition {current.value} -> {new_state.value} is forbidden")
                if broker_order_id is not None and not broker_order_id.strip():
                    raise ValueError("broker_order_id cannot be blank")
                existing_order_id = row["broker_order_id"]
                if existing_order_id and broker_order_id and existing_order_id != broker_order_id:
                    raise ExecutionStateError("broker order identity cannot be replaced")
                stored_order_id = broker_order_id or existing_order_id
                self._db.execute(
                    """UPDATE execution_intents SET state=?,broker_order_id=?,updated_at_utc=?
                    WHERE idempotency_key=?""",
                    (new_state.value, stored_order_id, now, idempotency_key),
                )
                self._db.execute(
                    """INSERT INTO execution_events
                    (idempotency_key,previous_state,state,occurred_at_utc,evidence_json)
                    VALUES (?,?,?,?,?)""",
                    (idempotency_key, current.value, new_state.value, now, evidence_json),
                )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        result = self.get(idempotency_key)
        if result is None:
            raise ExecutionStateError("transitioned intent disappeared")
        return result

    def get(self, idempotency_key: str) -> ExecutionIntent | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM execution_intents WHERE idempotency_key=?", (idempotency_key,)
            ).fetchone()
        return None if row is None else self._intent_from_row(row)

    def list_all(self) -> tuple[ExecutionIntent, ...]:
        """Return all persisted intents in deterministic update/key order."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM execution_intents ORDER BY updated_at_utc,idempotency_key"
            ).fetchall()
        return tuple(self._intent_from_row(row) for row in rows)

    def events(self, idempotency_key: str) -> tuple[ExecutionEvent, ...]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM execution_events WHERE idempotency_key=? ORDER BY sequence",
                (idempotency_key,),
            ).fetchall()
        return tuple(
            ExecutionEvent(
                int(row["sequence"]), str(row["idempotency_key"]),
                None if row["previous_state"] is None else ExecutionState(str(row["previous_state"])),
                ExecutionState(str(row["state"])), _parse_time(str(row["occurred_at_utc"])),
                json.loads(str(row["evidence_json"])),
            )
            for row in rows
        )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> "ExecutionStateStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
