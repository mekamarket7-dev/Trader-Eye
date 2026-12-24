"""Read-only HTTPS client for authenticated Cloud Core snapshot ingestion."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class CloudSyncError(RuntimeError):
    """Cloud ingestion could not be confirmed; local evidence remains durable."""


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(
        self,
        request: Request,
        file_pointer: Any,
        code: int,
        message: str,
        headers: Any,
        new_url: str,
    ) -> Request | None:
        return None


class SQLiteRequestSequenceStore:
    """Durable monotonic per-agent sequence counter stored with SQLite WAL."""

    def __init__(self, database_path: str | Path) -> None:
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(
            self.path, timeout=10.0, isolation_level=None, check_same_thread=False
        )
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("PRAGMA busy_timeout=10000")
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS agent_request_sequences (
                agent_id TEXT PRIMARY KEY,
                last_sequence INTEGER NOT NULL CHECK(last_sequence >= 0)
            )"""
        )
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS cloud_bar_cursors (
                agent_id TEXT NOT NULL,
                symbol TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                last_open_time_utc TEXT NOT NULL,
                PRIMARY KEY(agent_id, symbol, timeframe)
            )"""
        )

    def next_sequence(self, agent_id: str) -> int:
        if not agent_id.strip() or len(agent_id) > 100:
            raise ValueError("agent_id must contain 1..100 characters")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            self._db.execute(
                "INSERT OR IGNORE INTO agent_request_sequences(agent_id,last_sequence) VALUES (?,0)",
                (agent_id,),
            )
            self._db.execute(
                "UPDATE agent_request_sequences SET last_sequence=last_sequence+1 WHERE agent_id=?",
                (agent_id,),
            )
            row = self._db.execute(
                "SELECT last_sequence FROM agent_request_sequences WHERE agent_id=?",
                (agent_id,),
            ).fetchone()
            if row is None:
                raise RuntimeError("failed to persist agent request sequence")
            sequence = int(row[0])
            self._db.execute("COMMIT")
            return sequence
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def last_bar_cursor(self, agent_id: str, symbol: str, timeframe: str) -> str | None:
        row = self._db.execute(
            """SELECT last_open_time_utc FROM cloud_bar_cursors
               WHERE agent_id=? AND symbol=? AND timeframe=?""",
            (agent_id, symbol, timeframe),
        ).fetchone()
        return str(row[0]) if row else None

    def advance_bar_cursor(
        self, agent_id: str, symbol: str, timeframe: str, open_time_utc: str,
    ) -> None:
        if not agent_id.strip() or not symbol or symbol != symbol.upper() or not timeframe:
            raise ValueError("bar cursor identity is invalid")
        if not open_time_utc:
            raise ValueError("bar cursor timestamp is required")
        self._db.execute(
            """INSERT INTO cloud_bar_cursors(agent_id,symbol,timeframe,last_open_time_utc)
               VALUES (?,?,?,?)
               ON CONFLICT(agent_id,symbol,timeframe) DO UPDATE SET
                 last_open_time_utc=excluded.last_open_time_utc
               WHERE cloud_bar_cursors.last_open_time_utc < excluded.last_open_time_utc""",
            (agent_id, symbol, timeframe, open_time_utc),
        )

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> SQLiteRequestSequenceStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


@dataclass(frozen=True, slots=True)
class CloudSyncReceipt:
    status_code: int
    response_body: Mapping[str, Any]
    sequence: int


class CloudSnapshotSender:
    """Signs exact JSON bytes and sends them to the HTTPS-only ingress endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        agent_id: str,
        hmac_secret: bytes,
        sequence_store: SQLiteRequestSequenceStore,
        timeout_seconds: float = 10.0,
    ) -> None:
        parsed = urlsplit(base_url)
        if (
            parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.fragment
            or parsed.username is not None or parsed.password is not None
        ):
            raise ValueError("Cloud Core base URL must be HTTPS without credentials, query or fragment")
        if not agent_id.strip() or len(agent_id) > 100:
            raise ValueError("agent_id must contain 1..100 characters")
        if len(hmac_secret) < 32:
            raise ValueError("agent HMAC key must contain at least 32 bytes")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive")
        self._base_url = base_url.rstrip("/") + "/"
        self._url = urljoin(self._base_url, "internal/v1/mt5/snapshot")
        self._agent_id = agent_id
        self._secret = bytes(hmac_secret)
        self._sequences = sequence_store
        self._timeout = timeout_seconds

    @staticmethod
    def secret_from_base64(value: str) -> bytes:
        try:
            secret = base64.b64decode(value, validate=True)
        except ValueError as exc:
            raise ValueError("TRADER_EYE_AGENT_HMAC_KEY_B64 must be valid base64") from exc
        if len(secret) < 32:
            raise ValueError("agent HMAC key must contain at least 32 bytes")
        return secret

    def send(self, payload: Mapping[str, Any]) -> CloudSyncReceipt:
        try:
            body = json.dumps(
                payload, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise CloudSyncError("snapshot payload is not valid canonical JSON") from exc
        if not body or len(body) > 2_000_000:
            raise CloudSyncError("snapshot body is empty or exceeds the 2 MB limit")

        sequence = self._sequences.next_sequence(self._agent_id)
        timestamp = int(time.time())
        nonce = secrets.token_hex(16)
        body_hash = hashlib.sha256(body).hexdigest()
        message = (
            f"{self._agent_id}\n{timestamp}\n{nonce}\n{sequence}\n{body_hash}"
        ).encode("utf-8")
        signature = hmac.new(self._secret, message, hashlib.sha256).hexdigest()
        request = Request(
            self._url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Trader-Eye-Agent-Id": self._agent_id,
                "X-Trader-Eye-Timestamp": str(timestamp),
                "X-Trader-Eye-Nonce": nonce,
                "X-Trader-Eye-Sequence": str(sequence),
                "X-Trader-Eye-Signature": signature,
            },
        )
        try:
            opener = build_opener(_NoRedirectHandler())
            with opener.open(request, timeout=self._timeout) as response:
                raw_response = response.read(64_000)
                if response.status < 200 or response.status >= 300:
                    raise CloudSyncError(f"Cloud Core returned HTTP {response.status}")
        except HTTPError as exc:
            raise CloudSyncError(f"Cloud Core rejected snapshot with HTTP {exc.code}") from exc
        except URLError as exc:
            raise CloudSyncError("Cloud Core connection failed; local snapshot remains stored") from exc
        try:
            decoded = json.loads(raw_response) if raw_response else {}
        except json.JSONDecodeError as exc:
            raise CloudSyncError("Cloud Core returned an invalid response") from exc
        if not isinstance(decoded, dict):
            raise CloudSyncError("Cloud Core response must be a JSON object")
        return CloudSyncReceipt(response.status, decoded, sequence)


    def send_market_bars(
        self, account: Mapping[str, Any], bars: Sequence[Mapping[str, Any]],
    ) -> CloudSyncReceipt:
        payload = {
            "account": {
                "login": account.get("login"),
                "server": account.get("server"),
                "currency": account.get("currency"),
            },
            "bars": list(bars),
        }
        try:
            body = json.dumps(
                payload, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise CloudSyncError("market bar batch is not valid canonical JSON") from exc
        if not body or len(body) > 2_000_000:
            raise CloudSyncError("market bar batch is empty or exceeds the 2 MB limit")
        sequence = self._sequences.next_sequence(self._agent_id)
        timestamp = int(time.time())
        nonce = secrets.token_hex(16)
        body_hash = hashlib.sha256(body).hexdigest()
        message = (
            f"{self._agent_id}\\n{timestamp}\\n{nonce}\\n{sequence}\\n{body_hash}"
        ).encode("utf-8")
        signature = hmac.new(self._secret, message, hashlib.sha256).hexdigest()
        request = Request(
            urljoin(self._base_url, "internal/v1/mt5/bars"),
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Trader-Eye-Agent-Id": self._agent_id,
                "X-Trader-Eye-Timestamp": str(timestamp),
                "X-Trader-Eye-Nonce": nonce,
                "X-Trader-Eye-Sequence": str(sequence),
                "X-Trader-Eye-Signature": signature,
            },
        )
        try:
            opener = build_opener(_NoRedirectHandler())
            with opener.open(request, timeout=self._timeout) as response:
                raw_response = response.read(64_000)
                if response.status < 200 or response.status >= 300:
                    raise CloudSyncError(f"Cloud Core returned HTTP {response.status}")
        except HTTPError as exc:
            raise CloudSyncError(f"Cloud Core rejected market bars with HTTP {exc.code}") from exc
        except URLError as exc:
            raise CloudSyncError("Cloud Core market bar connection failed") from exc
        try:
            decoded = json.loads(raw_response) if raw_response else {}
        except json.JSONDecodeError as exc:
            raise CloudSyncError("Cloud Core returned an invalid market bar response") from exc
        if not isinstance(decoded, dict):
            raise CloudSyncError("Cloud Core market bar response must be a JSON object")
        return CloudSyncReceipt(response.status, decoded, sequence)

    def sync_market_bars(
        self,
        *,
        account: Mapping[str, Any],
        bars: Sequence[Mapping[str, Any]],
        batch_size: int = 500,
    ) -> dict[str, int]:
        if not 1 <= batch_size <= 5000:
            raise ValueError("market bar batch_size must be between 1 and 5000")
        grouped: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
        for bar in bars:
            symbol = bar.get("symbol")
            timeframe = bar.get("timeframe")
            opened = bar.get("open_time_utc")
            if (
                not isinstance(symbol, str) or not symbol or symbol != symbol.upper()
                or not isinstance(timeframe, str) or not timeframe
                or not isinstance(opened, str) or not opened
            ):
                raise ValueError("market bar identity or open timestamp is invalid")
            grouped.setdefault((symbol, timeframe), []).append(bar)
        sent = 0
        for (symbol, timeframe), records in sorted(grouped.items()):
            ordered = sorted(records, key=lambda item: str(item["open_time_utc"]))
            cursor = self._sequences.last_bar_cursor(self._agent_id, symbol, timeframe)
            pending = [
                item for item in ordered
                if cursor is None or str(item["open_time_utc"]) > cursor
            ]
            for offset in range(0, len(pending), batch_size):
                batch = pending[offset:offset + batch_size]
                self.send_market_bars(account, batch)
                self._sequences.advance_bar_cursor(
                    self._agent_id, symbol, timeframe, str(batch[-1]["open_time_utc"])
                )
                sent += len(batch)
        return {"received": len(bars), "sent": sent, "series": len(grouped)}

def build_cloud_snapshot_payload(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Map the local observation envelope to the strict Cloud Core wire contract."""
    required = {
        "account", "symbols", "quotes", "positions", "orders", "deals",
        "historical_orders", "captured_at_utc",
    }
    if not required.issubset(snapshot):
        raise ValueError("local snapshot is missing fields required for Cloud Core ingestion")
    return {
        "account": snapshot["account"],
        "symbol_specs": list(snapshot["symbols"].values()),
        "positions": snapshot["positions"],
        "orders": snapshot["orders"],
        "deals": snapshot["deals"],
        "quotes": list(snapshot["quotes"].values()),
        "historical_orders": snapshot["historical_orders"],
        "account_kind": "UNKNOWN",
        "observed_at_utc": snapshot["captured_at_utc"],
        "history_complete": snapshot.get("history_complete") is True,
        "positions_complete": snapshot.get("positions_complete") is True,
        "account_risk_state": snapshot.get("account_risk_state"),
        "account_risk_state_status": snapshot.get("account_risk_state_status", "SAFE_HOLD"),
        "account_risk_state_error": snapshot.get("account_risk_state_error"),
    }
