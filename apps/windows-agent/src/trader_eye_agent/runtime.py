"""Read-only snapshot runtime with local observation and reconciliation."""

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, cast

from trader_eye_agent.broker import ReadOnlyBroker
from trader_eye_domain.models import PositionSnapshot, SystemState
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal
from trader_eye_position_management import observe_positions
from trader_eye_reconciliation import reconcile_broker_state, reconcile_positions
from trader_eye_reconciliation.execution_state import ExecutionStateStore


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
        position_identifier=(
            int(payload["position_identifier"])
            if payload.get("position_identifier") is not None else None
        ),
    )


class ReadOnlyAgentRuntime:
    def __init__(
        self,
        broker: ReadOnlyBroker,
        journal: SQLiteEventJournal,
        symbols: tuple[str, ...],
        execution_state_store: ExecutionStateStore | None = None,
    ) -> None:
        normalized = tuple(dict.fromkeys(symbol.strip() for symbol in symbols if symbol.strip()))
        if not normalized:
            raise ValueError("at least one configured symbol is required")
        self._broker = broker
        self._journal = journal
        self._symbols = normalized
        self._execution_state_store = execution_state_store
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
            positions = self._broker.positions()
            orders = self._broker.orders()
            # Include every open-position and pending-order symbol, not only the watchlist.
            symbols_to_capture = tuple(dict.fromkeys(
                (*self._symbols, *(position.symbol for position in positions),
                 *(order.symbol for order in orders))
            ))
            specs = {symbol: self._broker.symbol_spec(symbol) for symbol in symbols_to_capture}
            quotes = {symbol: self._broker.quote(symbol) for symbol in symbols_to_capture}

            history_end = datetime.now(timezone.utc)
            history_start = history_end.replace(hour=0, minute=0, second=0, microsecond=0)
            if history_start >= history_end:
                history_start = history_end - timedelta(seconds=1)
            history_errors: dict[str, str] = {}
            try:
                historical_orders = self._broker.history_orders(history_start, history_end)
            except Exception as exc:
                historical_orders = ()
                history_errors["orders"] = type(exc).__name__
            try:
                deals = self._broker.history_deals(history_start, history_end)
            except Exception as exc:
                deals = ()
                history_errors["deals"] = type(exc).__name__

            previous_event = self._journal.latest_event("BROKER_READ_ONLY_SNAPSHOT")
            previous_positions = None
            if previous_event is not None:
                previous_positions = tuple(
                    _position_from_payload(item)
                    for item in previous_event.payload.get("positions", [])
                )
            position_reconciliation = reconcile_positions(previous_positions, positions)
            observations = observe_positions(positions, quotes)
            intents = (
                self._execution_state_store.list_all()
                if self._execution_state_store is not None else ()
            )
            broker_reconciliation = reconcile_broker_state(
                account=account,
                positions=positions,
                active_orders=orders,
                historical_orders=historical_orders,
                deals=deals,
                intents=intents,
                history_complete=False,
                positions_complete=True,
            )

            snapshot = {
                "account": asdict(account),
                "symbols": {key: asdict(value) for key, value in specs.items()},
                "quotes": {key: asdict(value) for key, value in quotes.items()},
                "positions": [asdict(item) for item in positions],
                "orders": [asdict(item) for item in orders],
                "historical_orders": [asdict(item) for item in historical_orders],
                "deals": [asdict(item) for item in deals],
                "history_window_start_utc": history_start,
                "history_window_end_utc": history_end,
                "history_complete": False,
                "history_coverage": "REQUESTED_UTC_DAY_ONLY_UNVERIFIED",
                "history_errors": history_errors,
                "positions_complete": True,
                "account_kind": "UNKNOWN",
                "position_observations": [asdict(item) for item in observations],
                "reconciliation": asdict(position_reconciliation),
                "broker_reconciliation": asdict(broker_reconciliation),
                "captured_at_utc": datetime.now(timezone.utc),
            }
            journal_payload = cast(dict[str, Any], _json_value(snapshot))
            journal_payload["account"]["login"] = f"***{str(account.login)[-4:]}"
            self._journal.append("BROKER_READ_ONLY_SNAPSHOT", journal_payload)
            self._journal.append(
                "POSITION_RECONCILIATION",
                cast(dict[str, Any], _json_value(asdict(position_reconciliation))),
            )
            self._journal.append(
                "BROKER_RECONCILIATION",
                cast(dict[str, Any], _json_value(asdict(broker_reconciliation))),
            )
            self._journal.append(
                "POSITION_OBSERVATIONS",
                {"observations": _json_value([asdict(item) for item in observations])},
            )
            self._journal.append(
                "BROKER_HISTORY_SYNC_STATUS",
                {
                    "coverage": "REQUESTED_UTC_DAY_ONLY_UNVERIFIED",
                    "history_complete": False,
                    "errors": history_errors,
                    "window_start_utc": history_start.isoformat(),
                    "window_end_utc": history_end.isoformat(),
                },
            )
            self._journal.append(
                "AGENT_STATE_CHANGED",
                {"state": SystemState.READY_READ_ONLY.value, "mode": "READ_ONLY"},
            )
            self.state = SystemState.READY_READ_ONLY
            return cast(dict[str, Any], _json_value(snapshot))
        except Exception as exc:
            self.state = SystemState.SAFE_HOLD
            try:
                self._journal.append(
                    "AGENT_SAFE_HOLD",
                    {"reason": type(exc).__name__, "message": str(exc)[:500]},
                )
            except Exception:
                pass
            raise
        finally:
            self._broker.close()
