"""Read-only snapshot runtime with fail-closed health transitions."""

from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from trader_eye_agent.broker import ReadOnlyBroker
from trader_eye_domain.models import SystemState
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return value


class ReadOnlyAgentRuntime:
    def __init__(
        self,
        broker: ReadOnlyBroker,
        journal: SQLiteEventJournal,
        symbols: tuple[str, ...],
    ) -> None:
        normalized = tuple(dict.fromkeys(symbol.strip() for symbol in symbols if symbol.strip()))
        if not normalized:
            raise ValueError("at least one configured symbol is required")
        self._broker = broker
        self._journal = journal
        self._symbols = normalized
        self.state = SystemState.STARTING

    def capture_once(self) -> dict[str, Any]:
        self.state = SystemState.CONNECTING
        try:
            self._broker.connect()
            if not self._broker.is_connected():
                raise RuntimeError("broker did not report a healthy connection")
            self.state = SystemState.SNAPSHOTTING
            account = self._broker.account_snapshot()
            specs = {symbol: self._broker.symbol_spec(symbol) for symbol in self._symbols}
            quotes = {symbol: self._broker.quote(symbol) for symbol in self._symbols}
            positions = self._broker.positions()
            orders = self._broker.orders()
            snapshot = {
                "account": asdict(account),
                "symbols": {key: asdict(value) for key, value in specs.items()},
                "quotes": {key: asdict(value) for key, value in quotes.items()},
                "positions": [asdict(item) for item in positions],
                "orders": [asdict(item) for item in orders],
                "captured_at_utc": datetime.now(timezone.utc),
            }
            journal_payload = _json_value(snapshot)
            journal_payload["account"]["login"] = f"***{str(account.login)[-4:]}"
            self._journal.append("BROKER_READ_ONLY_SNAPSHOT", journal_payload)
            self._journal.append(
                "AGENT_STATE_CHANGED",
                {"state": SystemState.READY_READ_ONLY.value, "mode": "READ_ONLY"},
            )
            self.state = SystemState.READY_READ_ONLY
            return snapshot
        except Exception as exc:
            self.state = SystemState.SAFE_HOLD
            self._journal.append(
                "AGENT_SAFE_HOLD",
                {"reason": type(exc).__name__, "message": str(exc)[:500]},
            )
            raise
        finally:
            self._broker.close()
