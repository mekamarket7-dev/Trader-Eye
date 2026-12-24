"""Durable, account-scoped local store for MT5 historical orders and deals.

Deals are immutable by broker ticket. A conflicting payload is an integrity error,
not an update. Historical order changes are retained as observations.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from trader_eye_domain.history import DealSnapshot, HistoricalOrderSnapshot


class BrokerHistoryConflict(RuntimeError):
    """A broker reused an immutable deal ticket for different content."""


@dataclass(frozen=True, slots=True)
class HistorySyncResult:
    orders_seen: int
    orders_inserted: int
    orders_changed: int
    deals_seen: int
    deals_inserted: int
    deals_unchanged: int


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    return value


def _canonical(record: HistoricalOrderSnapshot | DealSnapshot) -> tuple[str, str]:
    payload = json.dumps(
        _json_value(asdict(record)),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return payload, hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SQLiteBrokerHistoryStore:
    """SQLite WAL-backed historical order/deal store, partitioned by account key."""

    def __init__(self, database_path: str | Path) -> None:
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(
            path, timeout=10, isolation_level=None, check_same_thread=False
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("PRAGMA busy_timeout=10000")
        self._lock = threading.RLock()
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS broker_history_orders (
                account_key TEXT NOT NULL,
                ticket INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                first_seen_at_utc TEXT NOT NULL,
                last_seen_at_utc TEXT NOT NULL,
                PRIMARY KEY (account_key, ticket)
            );
            CREATE TABLE IF NOT EXISTS broker_history_order_observations (
                account_key TEXT NOT NULL,
                ticket INTEGER NOT NULL,
                payload_hash TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                PRIMARY KEY (account_key, ticket, payload_hash)
            );
            CREATE INDEX IF NOT EXISTS idx_history_order_observations
                ON broker_history_order_observations(account_key, ticket, observed_at_utc);
            CREATE TABLE IF NOT EXISTS broker_history_deals (
                account_key TEXT NOT NULL,
                ticket INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                first_seen_at_utc TEXT NOT NULL,
                PRIMARY KEY (account_key, ticket)
            );
            CREATE INDEX IF NOT EXISTS idx_history_deals_account_ticket
                ON broker_history_deals(account_key, ticket);
            """
        )

    @staticmethod
    def _account_key(value: str) -> str:
        normalized = value.strip()
        if not normalized or len(normalized) > 256:
            raise ValueError("account_key must contain 1..256 non-whitespace characters")
        return normalized

    @staticmethod
    def _unique_records(
        records: tuple[HistoricalOrderSnapshot, ...] | tuple[DealSnapshot, ...],
        label: str,
    ) -> dict[int, tuple[str, str]]:
        result: dict[int, tuple[str, str]] = {}
        for record in records:
            payload, digest = _canonical(record)
            previous = result.get(record.ticket)
            if previous is not None and previous[1] != digest:
                raise BrokerHistoryConflict(
                    f"conflicting duplicate {label} ticket in one broker response: {record.ticket}"
                )
            result[record.ticket] = (payload, digest)
        return result

    def sync(
        self,
        account_key: str,
        orders: tuple[HistoricalOrderSnapshot, ...],
        deals: tuple[DealSnapshot, ...],
        observed_at_utc: datetime | None = None,
    ) -> HistorySyncResult:
        key = self._account_key(account_key)
        observed = observed_at_utc or datetime.now(timezone.utc)
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("observed_at_utc must be timezone-aware")
        if observed.utcoffset() != timezone.utc.utcoffset(observed):
            raise ValueError("observed_at_utc must be normalized to UTC")
        observed_text = observed.isoformat()
        order_rows = self._unique_records(orders, "order")
        deal_rows = self._unique_records(deals, "deal")
        inserted_orders = changed_orders = inserted_deals = unchanged_deals = 0

        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for ticket, (payload, digest) in order_rows.items():
                    existing = self._db.execute(
                        "SELECT payload_hash FROM broker_history_orders "
                        "WHERE account_key=? AND ticket=?",
                        (key, ticket),
                    ).fetchone()
                    if existing is None:
                        self._db.execute(
                            "INSERT INTO broker_history_orders "
                            "(account_key,ticket,payload_json,payload_hash,first_seen_at_utc,last_seen_at_utc) "
                            "VALUES (?,?,?,?,?,?)",
                            (key, ticket, payload, digest, observed_text, observed_text),
                        )
                        inserted_orders += 1
                    elif str(existing["payload_hash"]) != digest:
                        self._db.execute(
                            "INSERT OR IGNORE INTO broker_history_order_observations "
                            "(account_key,ticket,payload_hash,observed_at_utc,payload_json) "
                            "VALUES (?,?,?,?,?)",
                            (key, ticket, str(existing["payload_hash"]), observed_text, ""),
                        )
                        self._db.execute(
                            "INSERT OR IGNORE INTO broker_history_order_observations "
                            "(account_key,ticket,payload_hash,observed_at_utc,payload_json) "
                            "VALUES (?,?,?,?,?)",
                            (key, ticket, digest, observed_text, payload),
                        )
                        self._db.execute(
                            "UPDATE broker_history_orders SET payload_json=?,payload_hash=?,last_seen_at_utc=? "
                            "WHERE account_key=? AND ticket=?",
                            (payload, digest, observed_text, key, ticket),
                        )
                        changed_orders += 1
                    else:
                        self._db.execute(
                            "UPDATE broker_history_orders SET last_seen_at_utc=? "
                            "WHERE account_key=? AND ticket=?",
                            (observed_text, key, ticket),
                        )

                for ticket, (payload, digest) in deal_rows.items():
                    existing = self._db.execute(
                        "SELECT payload_hash FROM broker_history_deals "
                        "WHERE account_key=? AND ticket=?",
                        (key, ticket),
                    ).fetchone()
                    if existing is None:
                        self._db.execute(
                            "INSERT INTO broker_history_deals "
                            "(account_key,ticket,payload_json,payload_hash,first_seen_at_utc) "
                            "VALUES (?,?,?,?,?)",
                            (key, ticket, payload, digest, observed_text),
                        )
                        inserted_deals += 1
                    elif str(existing["payload_hash"]) != digest:
                        raise BrokerHistoryConflict(
                            f"immutable broker deal changed: account={key}, ticket={ticket}"
                        )
                    else:
                        unchanged_deals += 1
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise

        return HistorySyncResult(
            len(order_rows), inserted_orders, changed_orders,
            len(deal_rows), inserted_deals, unchanged_deals,
        )

    def orders(self, account_key: str) -> tuple[dict[str, Any], ...]:
        key = self._account_key(account_key)
        with self._lock:
            rows = self._db.execute(
                "SELECT payload_json FROM broker_history_orders "
                "WHERE account_key=? ORDER BY ticket",
                (key,),
            ).fetchall()
        return tuple(json.loads(str(row["payload_json"])) for row in rows)

    def deals(self, account_key: str) -> tuple[dict[str, Any], ...]:
        key = self._account_key(account_key)
        with self._lock:
            rows = self._db.execute(
                "SELECT payload_json FROM broker_history_deals "
                "WHERE account_key=? ORDER BY ticket",
                (key,),
            ).fetchall()
        return tuple(json.loads(str(row["payload_json"])) for row in rows)

    def order_observations(self, account_key: str, ticket: int) -> tuple[dict[str, Any], ...]:
        key = self._account_key(account_key)
        with self._lock:
            rows = self._db.execute(
                "SELECT payload_json FROM broker_history_order_observations "
                "WHERE account_key=? AND ticket=? AND payload_json <> '' "
                "ORDER BY observed_at_utc, payload_hash",
                (key, ticket),
            ).fetchall()
        return tuple(json.loads(str(row["payload_json"])) for row in rows)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> "SQLiteBrokerHistoryStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
