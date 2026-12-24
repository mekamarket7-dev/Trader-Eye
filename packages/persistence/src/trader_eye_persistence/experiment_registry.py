"""Immutable SQLite registry for reproducible strategy experiment evidence."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping


class ExperimentConflict(RuntimeError):
    """An experiment ID was reused with different immutable content."""


@dataclass(frozen=True, slots=True)
class ExperimentRecord:
    run_id: str
    strategy_id: str
    strategy_version: str
    dataset_fingerprint: str
    config_sha256: str
    source_commit_sha: str
    artifact_sha256: str
    started_at_utc: datetime
    completed_at_utc: datetime
    promotion_decision: str
    metrics: Mapping[str, object]

    def __post_init__(self) -> None:
        for name, value in (
            ("run_id", self.run_id),
            ("strategy_id", self.strategy_id),
            ("strategy_version", self.strategy_version),
        ):
            if not value.strip():
                raise ValueError(f"{name} is required")
        for name, value, length in (
            ("dataset_fingerprint", self.dataset_fingerprint, 64),
            ("config_sha256", self.config_sha256, 64),
            ("source_commit_sha", self.source_commit_sha, 40),
            ("artifact_sha256", self.artifact_sha256, 64),
        ):
            if len(value) != length or re.fullmatch(r"[0-9a-fA-F]+", value) is None:
                raise ValueError(f"{name} must be a {length}-character hexadecimal hash")
        for name, timestamp in (
            ("started_at_utc", self.started_at_utc),
            ("completed_at_utc", self.completed_at_utc),
        ):
            if timestamp.tzinfo is None or timestamp.utcoffset() != timezone.utc.utcoffset(timestamp):
                raise ValueError(f"{name} must be normalized to UTC")
        if self.completed_at_utc < self.started_at_utc:
            raise ValueError("completed_at_utc cannot precede started_at_utc")
        if self.promotion_decision not in {"REJECTED", "ELIGIBLE_FOR_DEMO_REVIEW"}:
            raise ValueError("promotion_decision is invalid")
        try:
            json.dumps(
                dict(self.metrics), sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False, default=str,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("experiment metrics must be finite JSON-compatible values") from exc


class SQLiteExperimentRegistry:
    """Append-only registry: no API is provided to update or delete a run."""

    def __init__(self, path: str | Path) -> None:
        self._db = sqlite3.connect(str(path), timeout=10, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS strategy_experiments (
                run_id TEXT PRIMARY KEY,
                strategy_id TEXT NOT NULL,
                strategy_version TEXT NOT NULL,
                dataset_fingerprint TEXT NOT NULL,
                config_sha256 TEXT NOT NULL,
                source_commit_sha TEXT NOT NULL,
                artifact_sha256 TEXT NOT NULL,
                started_at_utc TEXT NOT NULL,
                completed_at_utc TEXT NOT NULL,
                promotion_decision TEXT NOT NULL,
                metrics_json TEXT NOT NULL,
                record_sha256 TEXT NOT NULL
            )"""
        )
        self._db.commit()
        self._lock = threading.RLock()

    @staticmethod
    def _canonical(record: ExperimentRecord) -> str:
        return json.dumps(
            {
                "run_id": record.run_id,
                "strategy_id": record.strategy_id,
                "strategy_version": record.strategy_version,
                "dataset_fingerprint": record.dataset_fingerprint.lower(),
                "config_sha256": record.config_sha256.lower(),
                "source_commit_sha": record.source_commit_sha.lower(),
                "artifact_sha256": record.artifact_sha256.lower(),
                "started_at_utc": record.started_at_utc.isoformat(),
                "completed_at_utc": record.completed_at_utc.isoformat(),
                "promotion_decision": record.promotion_decision,
                "metrics": dict(record.metrics),
            },
            sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False, default=str,
        )

    def record(self, record: ExperimentRecord) -> bool:
        canonical = self._canonical(record)
        record_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        metrics_json = json.dumps(
            dict(record.metrics), sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False, default=str,
        )
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT record_sha256 FROM strategy_experiments WHERE run_id=?",
                    (record.run_id,),
                ).fetchone()
                if existing is not None:
                    self._db.rollback()
                    if str(existing[0]) == record_hash:
                        return False
                    raise ExperimentConflict(
                        "experiment run_id already exists with different immutable evidence"
                    )
                self._db.execute(
                    """INSERT INTO strategy_experiments
                       (run_id,strategy_id,strategy_version,dataset_fingerprint,
                        config_sha256,source_commit_sha,artifact_sha256,
                        started_at_utc,completed_at_utc,promotion_decision,
                        metrics_json,record_sha256)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record.run_id, record.strategy_id, record.strategy_version,
                        record.dataset_fingerprint.lower(), record.config_sha256.lower(),
                        record.source_commit_sha.lower(), record.artifact_sha256.lower(),
                        record.started_at_utc.isoformat(), record.completed_at_utc.isoformat(),
                        record.promotion_decision, metrics_json, record_hash,
                    ),
                )
                self._db.commit()
                return True
            except Exception:
                self._db.rollback()
                raise

    def get(self, run_id: str) -> ExperimentRecord | None:
        with self._lock:
            row = self._db.execute(
                """SELECT run_id,strategy_id,strategy_version,dataset_fingerprint,
                          config_sha256,source_commit_sha,artifact_sha256,
                          started_at_utc,completed_at_utc,promotion_decision,metrics_json,
                          record_sha256
                   FROM strategy_experiments WHERE run_id=?""",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        record = ExperimentRecord(
            str(row[0]), str(row[1]), str(row[2]), str(row[3]), str(row[4]),
            str(row[5]), str(row[6]), datetime.fromisoformat(str(row[7])),
            datetime.fromisoformat(str(row[8])), str(row[9]), json.loads(str(row[10])),
        )
        actual_hash = hashlib.sha256(
            self._canonical(record).encode("utf-8")
        ).hexdigest()
        if actual_hash != str(row[11]):
            raise ExperimentConflict("stored experiment record hash does not match its content")
        return record

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> SQLiteExperimentRegistry:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
