"""Orchestrate a bounded, read-only MT5 history sync into local durable storage."""

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
from typing import Any

from trader_eye_agent.broker import BrokerConnectionError, ReadOnlyBroker
from trader_eye_domain.models import AccountSnapshot
from trader_eye_persistence.history_store import (
    HistorySyncResult,
    SQLiteBrokerHistoryStore,
)
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal


def _validate_range(start_utc: datetime, end_utc: datetime) -> None:
    for name, value in (("start_utc", start_utc), ("end_utc", end_utc)):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
        if value.utcoffset() != timezone.utc.utcoffset(value):
            raise ValueError(f"{name} must be normalized to UTC")
    if start_utc >= end_utc:
        raise ValueError("history range start must be earlier than end")


def _account_key(account: AccountSnapshot) -> str:
    return f"{account.server.strip()}|{account.login}"


class BrokerHistorySync:
    """Read broker history and persist idempotently; never submits or modifies orders."""

    def __init__(
        self,
        broker: ReadOnlyBroker,
        history_store: SQLiteBrokerHistoryStore,
        journal: SQLiteEventJournal,
    ) -> None:
        self._broker = broker
        self._history_store = history_store
        self._journal = journal

    def sync_once(self, start_utc: datetime, end_utc: datetime) -> HistorySyncResult:
        _validate_range(start_utc, end_utc)
        self._journal.verify_integrity()
        try:
            self._broker.connect()
            if not self._broker.is_connected():
                raise BrokerConnectionError("broker disconnected before history sync")
            account = self._broker.account_snapshot()
            key = _account_key(account)
            orders = self._broker.history_orders(start_utc, end_utc)
            deals = self._broker.history_deals(start_utc, end_utc)
            result = self._history_store.sync(key, orders, deals)
            account_ref = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
            self._journal.append(
                "BROKER_HISTORY_SYNC",
                {
                    "account_ref": account_ref,
                    "window_start_utc": start_utc.isoformat(),
                    "window_end_utc": end_utc.isoformat(),
                    "coverage": "REQUESTED_RANGE_ONLY",
                    "counts": asdict(result),
                    "empty_result_is_not_proof_of_no_execution": True,
                },
            )
            return result
        except Exception as exc:
            try:
                self._journal.append(
                    "BROKER_HISTORY_SYNC_FAILED",
                    {
                        "error_type": type(exc).__name__,
                        "message": str(exc)[:500],
                        "window_start_utc": start_utc.isoformat(),
                        "window_end_utc": end_utc.isoformat(),
                    },
                )
            except Exception:
                pass
            raise
        finally:
            self._broker.close()
