"""Read-only snapshot runtime with local observation and reconciliation."""

from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from trader_eye_agent.broker import ReadOnlyBroker
from trader_eye_domain.models import PositionSnapshot, SystemState
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal
from trader_eye_position_management import observe_positions
from trader_eye_reconciliation import reconcile_positions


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


def _position_from_payload(payload: dict[str, Any]) -> PositionSnapshot:
    return PositionSnapshot(
        ticket=int(payload["ticket"]),
        symbol=str(payload["symbol"]),
        side=str(payload["side"]),
        volume=Decimal(str(payload["volume"])),
        price_open=Decimal(str(payload["price_open"])),
        stop_loss=Decimal(str(payload["stop_loss"])),
        take_profit=Decimal(str(payload["take_profit"])),
        profit=Decimal(str(payload["profit"])),
        time_utc=datetime.fromisoformat(str(payload["time_utc"])),
    )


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
            self._journal.verify_integrity()
            self._broker.connect()
            if not self._broker.is_connected():
                raise RuntimeError("broker did not report a healthy connection")
            self.state = SystemState.SNAPSHOTTING
            account = self._broker.account_snapshot()
            specs = {symbol: self._broker.symbol_spec(symbol) for symbol in self._symbols}
            quotes = {symbol: self._broker.quote(symbol) for symbol in self._symbols}
            positions = self._broker.positions()
            orders = self._broker.orders()

            previous_event = self._journal.latest_event("BROKER_READ_ONLY_SNAPSHOT")
            previous_positions = None
            if previous_event is not None:
                previous_positions = tuple(
                    _position_from_payload(item)
                    for item in previous_event.payload.get("positions", [])
                )
            reconciliation = reconcile_positions(previous_positions, positions)
            observations = observe_positions(positions, quotes)

            snapshot = {
                "account": asdict(account),
                "symbols": {key: asdict(value) for key, value in specs.items()},
                "quotes": {key: asdict(value) for key, value in quotes.items()},
                "positions": [asdict(item) for item in positions],
                "orders": [asdict(item) for item in orders],
                "position_observations": [asdict(item) for item in observations],
                "reconciliation": asdict(reconciliation),
                "captured_at_utc": datetime.now(timezone.utc),
            }
            journal_payload = _json_value(snapshot)
            journal_payload["account"]["login"] = f"***{str(account.login)[-4:]}"
            self._journal.append("BROKER_READ_ONLY_SNAPSHOT", journal_payload)
            self._journal.append(
                "POSITION_RECONCILIATION",
                _json_value(asdict(reconciliation)),
            )
            self._journal.append(
                "POSITION_OBSERVATIONS",
                {"observations": _json_value([asdict(item) for item in observations])},
            )
            self._journal.append(
                "AGENT_STATE_CHANGED",
                {"state": SystemState.READY_READ_ONLY.value, "mode": "READ_ONLY"},
            )
            self.state = SystemState.READY_READ_ONLY
            return _json_value(snapshot)
        except Exception as exc:
            self.state = SystemState.SAFE_HOLD
            try:
                self._journal.append(
                    "AGENT_SAFE_HOLD",
                    {"reason": type(exc).__name__, "message": str(exc)[:500]},
                )
            except Exception:
                # Preserve the original failure; a journal write failure is separately surfaced
                # by the process-level error handler and subsequent integrity check.
                pass
            raise
        finally:
            self._broker.close()
