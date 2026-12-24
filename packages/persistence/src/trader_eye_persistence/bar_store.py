"""Immutable, account-scoped SQLite OHLC bar storage."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from trader_eye_domain.market_data import BarTimeframe, OHLCBar


class BarHistoryConflict(RuntimeError):
    """The broker revised an already persisted closed bar."""


class SQLiteOHLCBarStore:
    def __init__(self, path: str | Path) -> None:
        self._db = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS ohlc_bars (
                account_key TEXT NOT NULL, symbol TEXT NOT NULL, timeframe TEXT NOT NULL,
                open_time_utc TEXT NOT NULL, payload_json TEXT NOT NULL, payload_hash TEXT NOT NULL,
                first_seen_at_utc TEXT NOT NULL,
                PRIMARY KEY(account_key,symbol,timeframe,open_time_utc)
            )"""
        )
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_ohlc_bars_range "
            "ON ohlc_bars(account_key,symbol,timeframe,open_time_utc)"
        )

    @staticmethod
    def _account_key(value: str) -> str:
        result = value.strip()
        if not result or len(result) > 256:
            raise ValueError("account_key must contain 1..256 non-whitespace characters")
        return hashlib.sha256(result.encode()).hexdigest()

    @staticmethod
    def _payload(bar: OHLCBar) -> tuple[str, str]:
        data = asdict(bar)
        data["timeframe"] = bar.timeframe.value
        for key in ("open_time_utc", "captured_at_utc"):
            data[key] = data[key].isoformat()
        for key in ("open", "high", "low", "close"):
            data[key] = str(data[key])
        payload = json.dumps(data, sort_keys=True, separators=(",", ":"))
        fingerprint = dict(data)
        # Capture time is observation metadata, not the immutable broker bar content.
        fingerprint.pop("captured_at_utc")
        canonical = json.dumps(fingerprint, sort_keys=True, separators=(",", ":"))
        return payload, hashlib.sha256(canonical.encode()).hexdigest()

    def sync(self, account_key: str, bars: tuple[OHLCBar, ...]) -> dict[str, int]:
        key = self._account_key(account_key)
        unique: dict[tuple[str, str, str], tuple[str, str]] = {}
        for bar in bars:
            if not bar.is_closed_at_capture:
                raise ValueError("only closed bars may be persisted")
            identity = (bar.symbol, bar.timeframe.value, bar.open_time_utc.isoformat())
            payload, digest = self._payload(bar)
            prior = unique.get(identity)
            if prior is not None and prior[1] != digest:
                raise BarHistoryConflict("conflicting duplicate bars in broker response")
            unique[identity] = (payload, digest)
        inserted = unchanged = 0
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for (symbol, timeframe, opened), (payload, digest) in unique.items():
                    row = self._db.execute(
                        "SELECT payload_hash FROM ohlc_bars WHERE account_key=? AND symbol=? "
                        "AND timeframe=? AND open_time_utc=?",
                        (key, symbol, timeframe, opened),
                    ).fetchone()
                    if row is None:
                        self._db.execute(
                            "INSERT INTO ohlc_bars VALUES (?,?,?,?,?,?,?)",
                            (key, symbol, timeframe, opened, payload, digest,
                             datetime.now(timezone.utc).isoformat()),
                        )
                        inserted += 1
                    elif str(row["payload_hash"]) != digest:
                        raise BarHistoryConflict(
                            f"immutable closed bar changed: {symbol} {timeframe} {opened}"
                        )
                    else:
                        unchanged += 1
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return {"received": len(unique), "inserted": inserted, "unchanged": unchanged}

    def latest_open_time(
        self, account_key: str, symbol: str, timeframe: BarTimeframe,
    ) -> datetime | None:
        key = self._account_key(account_key)
        with self._lock:
            row = self._db.execute(
                "SELECT open_time_utc FROM ohlc_bars WHERE account_key=? AND symbol=? "
                "AND timeframe=? ORDER BY open_time_utc DESC LIMIT 1",
                (key, symbol.upper(), timeframe.value),
            ).fetchone()
        return datetime.fromisoformat(str(row["open_time_utc"])) if row else None

    def load(
        self, account_key: str, symbol: str, timeframe: BarTimeframe,
        start_utc: datetime, end_utc: datetime,
    ) -> tuple[OHLCBar, ...]:
        for name, value in (("start_utc", start_utc), ("end_utc", end_utc)):
            if value.tzinfo is None or value.utcoffset() is None or value.utcoffset() != timezone.utc.utcoffset(value):
                raise ValueError(f"{name} must be normalized to UTC")
        if start_utc >= end_utc:
            raise ValueError("bar load range must be ordered")
        key = self._account_key(account_key)
        with self._lock:
            rows = self._db.execute(
                "SELECT payload_json FROM ohlc_bars WHERE account_key=? AND symbol=? "
                "AND timeframe=? AND open_time_utc>=? AND open_time_utc<? "
                "ORDER BY open_time_utc",
                (key, symbol.upper(), timeframe.value, start_utc.isoformat(), end_utc.isoformat()),
            ).fetchall()
        result = []
        for row in rows:
            data = json.loads(str(row["payload_json"]))
            data["timeframe"] = BarTimeframe(data["timeframe"])
            data["open_time_utc"] = datetime.fromisoformat(data["open_time_utc"])
            data["captured_at_utc"] = datetime.fromisoformat(data["captured_at_utc"])
            for name in ("open", "high", "low", "close"):
                data[name] = Decimal(data[name])
            result.append(OHLCBar(**data))
        return tuple(result)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> "SQLiteOHLCBarStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
