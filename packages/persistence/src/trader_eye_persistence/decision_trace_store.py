"""Append-only local SQLite storage for deterministic trade decision traces."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from trader_eye_risk.decision_pipeline import DecisionTrace


_GENESIS = "0" * 64


class SQLiteDecisionTraceStore:
    """Persist account-scoped traces with WAL durability and a tamper-evident chain."""

    def __init__(self, database_path: str | Path) -> None:
        self._database_path = str(database_path)
        if self._database_path == ":memory:":
            raise ValueError("decision trace storage requires a durable file-backed database")
        Path(self._database_path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            with connection:
                self._ensure_schema(connection)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._database_path, timeout=10)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=10000")
        return connection

    @staticmethod
    def _payload(trace: DecisionTrace) -> str:
        payload = {
            "input_fingerprint": trace.input_fingerprint,
            "outcome": trace.outcome.value,
            "reason_codes": trace.reason_codes,
            "gate_results": trace.gate_results,
            "decided_at_utc": trace.decided_at_utc.isoformat(),
            "policy_id": trace.policy_id,
            "policy_version": trace.policy_version,
            "code_version": trace.code_version,
            "model_versions": trace.model_versions,
            "market_data_quality_json": trace.market_data_quality_json,
            "bar_series_quality_json": trace.bar_series_quality_json,
            "risk_cost_evidence_json": trace.risk_cost_evidence_json,
        }
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )

    @staticmethod
    def _sha256(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @classmethod
    def _ensure_schema(cls, connection: sqlite3.Connection) -> None:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS decision_traces (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                account_login INTEGER NOT NULL CHECK (account_login > 0),
                decision_id TEXT NOT NULL UNIQUE,
                payload_json TEXT NOT NULL,
                trace_hash TEXT NOT NULL,
                previous_chain_hash TEXT NOT NULL,
                chain_hash TEXT NOT NULL,
                CHECK (length(decision_id) = 64),
                CHECK (length(trace_hash) = 64),
                CHECK (length(previous_chain_hash) = 64),
                CHECK (length(chain_hash) = 64)
            )
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS decision_traces_no_update
            BEFORE UPDATE ON decision_traces
            BEGIN
                SELECT RAISE(ABORT, 'decision traces are append-only');
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS decision_traces_no_delete
            BEFORE DELETE ON decision_traces
            BEGIN
                SELECT RAISE(ABORT, 'decision traces are append-only');
            END
            """
        )

    def record(self, account_login: int, trace: DecisionTrace) -> None:
        """Append a trace; exact retries are idempotent and conflicting IDs fail."""
        if type(account_login) is not int or account_login <= 0:
            raise ValueError("account_login must be a positive integer")
        payload_json = self._payload(trace)
        expected_trace_hash = self._sha256(payload_json)
        if trace.trace_hash != expected_trace_hash or trace.decision_id != expected_trace_hash:
            raise ValueError("decision trace hash does not match its canonical payload")

        with closing(self._connect()) as connection:
            self._ensure_schema(connection)
            connection.commit()
            try:
                connection.execute("BEGIN IMMEDIATE")
                existing = connection.execute(
                    """
                    SELECT account_login, payload_json, trace_hash
                    FROM decision_traces WHERE decision_id = ?
                    """,
                    (trace.decision_id,),
                ).fetchone()
                if existing is not None:
                    if existing != (account_login, payload_json, trace.trace_hash):
                        raise ValueError(
                            "decision ID already exists with conflicting evidence"
                        )
                    connection.commit()
                    return

                latest = connection.execute(
                    "SELECT chain_hash FROM decision_traces "
                    "ORDER BY sequence DESC LIMIT 1"
                ).fetchone()
                previous_hash = latest[0] if latest is not None else _GENESIS
                chain_hash = self._sha256(
                    f"{previous_hash}\n{account_login}\n{trace.decision_id}\n{trace.trace_hash}"
                )
                connection.execute(
                    """
                    INSERT INTO decision_traces (
                        account_login, decision_id, payload_json, trace_hash,
                        previous_chain_hash, chain_hash
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        account_login,
                        trace.decision_id,
                        payload_json,
                        trace.trace_hash,
                        previous_hash,
                        chain_hash,
                    ),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def verify_chain(self) -> bool:
        """Return False for altered payloads, deleted rows, or broken chain links."""
        with closing(self._connect()) as connection:
            with connection:
                self._ensure_schema(connection)
                rows = connection.execute(
                    """
                    SELECT account_login, decision_id, payload_json, trace_hash,
                           previous_chain_hash, chain_hash
                    FROM decision_traces ORDER BY sequence
                    """
                ).fetchall()
        previous_hash = _GENESIS
        for (
            account_login,
            decision_id,
            payload_json,
            trace_hash,
            stored_previous,
            chain_hash,
        ) in rows:
            if type(account_login) is not int or account_login <= 0:
                return False
            if stored_previous != previous_hash:
                return False
            if self._sha256(payload_json) != trace_hash:
                return False
            expected_chain_hash = self._sha256(
                f"{previous_hash}\n{account_login}\n{decision_id}\n{trace_hash}"
            )
            if chain_hash != expected_chain_hash:
                return False
            previous_hash = chain_hash
        return True

    def count(self) -> int:
        with closing(self._connect()) as connection:
            with connection:
                self._ensure_schema(connection)
                row = connection.execute("SELECT COUNT(*) FROM decision_traces").fetchone()
        return int(row[0]) if row is not None else 0
