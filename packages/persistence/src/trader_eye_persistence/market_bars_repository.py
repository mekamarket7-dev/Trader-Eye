"""Account-scoped, immutable persistence for authenticated MT5 OHLC bars."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable

from trader_eye_domain.market_data import OHLCBar
from trader_eye_persistence.postgres_repository import (
    DatabaseConnection,
    PersistenceIntegrityError,
    ReplayDetected,
    _environment_agent_connections,
    _value,
)


class PostgresMarketBarsRepository:
    """Persist only closed broker bars under the agent's bound broker account."""

    def __init__(
        self,
        connection_factory: Callable[[], DatabaseConnection] | None = None,
        *,
        agent_connection_factory: Callable[[str], DatabaseConnection] | None = None,
        agent_ids: tuple[str, ...] | None = None,
        broker_name: str = "MetaTrader 5",
    ) -> None:
        if not broker_name.strip():
            raise ValueError("broker_name is required")
        if connection_factory is not None and agent_connection_factory is not None:
            raise ValueError("provide only one database connection factory")
        self._connect_for_agent: Callable[[str], DatabaseConnection]
        self._configured_agent_ids: tuple[str, ...]
        if connection_factory is not None:
            self._connect_for_agent = lambda _agent_id: connection_factory()
            self._configured_agent_ids = ("test-agent",)
        elif agent_connection_factory is not None:
            self._connect_for_agent = agent_connection_factory
            self._configured_agent_ids = tuple(sorted(set(agent_ids or ())))
        else:
            self._connect_for_agent, self._configured_agent_ids = _environment_agent_connections()
        self._broker_name = broker_name.strip()

    @property
    def configured_agent_ids(self) -> tuple[str, ...]:
        return self._configured_agent_ids

    def sync_market_bars(
        self,
        *,
        account_login: int,
        broker_server: str,
        account_currency: str,
        agent_id: str,
        request_sequence: int,
        bars: tuple[OHLCBar, ...],
    ) -> dict[str, int]:
        if type(account_login) is not int or account_login <= 0:
            raise ValueError("account login must be a positive integer")
        if not broker_server.strip() or not account_currency.strip() or not agent_id.strip():
            raise ValueError("broker account and agent identity are required")
        if type(request_sequence) is not int or request_sequence <= 0:
            raise ValueError("request sequence must be a positive integer")
        unique: dict[tuple[str, str, datetime], OHLCBar] = {}
        for bar in bars:
            if not isinstance(bar, OHLCBar) or not bar.is_closed_at_capture:
                raise ValueError("only validated closed OHLC bars may be persisted")
            identity = (bar.symbol, bar.timeframe.value, bar.open_time_utc)
            previous = unique.get(identity)
            if previous is not None and previous != bar:
                raise PersistenceIntegrityError("duplicate market bar has conflicting evidence")
            unique[identity] = bar

        db = self._connect_for_agent(agent_id)
        inserted = unchanged = 0
        try:
            db.execute("BEGIN")
            account_row = db.execute(
                """SELECT id FROM trader_eye.broker_accounts
                   WHERE broker_name=%s AND server_name=%s AND login_id=%s
                     AND upper(account_currency)=upper(%s) AND is_enabled=true""",
                (self._broker_name, broker_server, account_login, account_currency),
            ).fetchone()
            if account_row is None:
                raise PersistenceIntegrityError(
                    "authenticated agent account is not registered in broker_accounts"
                )
            account_id = str(_value(account_row, "id"))
            now = datetime.now(timezone.utc)
            reservation = db.execute(
                """INSERT INTO trader_eye.agent_heartbeats
                   (agent_id,account_id,agent_version,operating_mode,system_state,
                    last_seen_at_utc,last_request_sequence,payload)
                   VALUES (%s,%s,'unknown','READ_ONLY','MARKET_BARS_SYNC',%s,%s,%s::jsonb)
                   ON CONFLICT (agent_id) DO UPDATE SET
                     account_id=EXCLUDED.account_id,
                     operating_mode=EXCLUDED.operating_mode,
                     system_state=EXCLUDED.system_state,
                     last_seen_at_utc=GREATEST(
                       trader_eye.agent_heartbeats.last_seen_at_utc,EXCLUDED.last_seen_at_utc
                     ),
                     last_request_sequence=EXCLUDED.last_request_sequence,
                     payload=EXCLUDED.payload
                   WHERE (trader_eye.agent_heartbeats.account_id IS NULL
                          OR trader_eye.agent_heartbeats.account_id=EXCLUDED.account_id)
                     AND trader_eye.agent_heartbeats.last_request_sequence
                         < EXCLUDED.last_request_sequence
                   RETURNING agent_id""",
                (agent_id, account_id, now, request_sequence,
                 '{"market_bars_sync":true}'),
            ).fetchone()
            if reservation is None:
                raise ReplayDetected("agent request sequence was already used or account binding changed")

            for bar in unique.values():
                values = (
                    account_id, agent_id, bar.symbol, bar.timeframe.value, bar.open_time_utc,
                    bar.open, bar.high, bar.low, bar.close, bar.tick_volume, bar.spread_points,
                    Decimal(bar.real_volume), True, bar.captured_at_utc,
                )
                row = db.execute(
                    """INSERT INTO trader_eye.market_bars
                       (account_id,source_id,symbol,timeframe,open_time_utc,open,high,low,close,
                        tick_volume,spread,real_volume,is_complete,captured_at_utc)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (account_id,source_id,symbol,timeframe,open_time_utc)
                         WHERE account_id IS NOT NULL
                       DO NOTHING RETURNING id""",
                    values,
                ).fetchone()
                if row is not None:
                    inserted += 1
                    continue
                old = db.execute(
                    """SELECT open,high,low,close,tick_volume,spread,real_volume,
                              is_complete,captured_at_utc
                       FROM trader_eye.market_bars
                       WHERE account_id=%s AND source_id=%s AND symbol=%s
                         AND timeframe=%s AND open_time_utc=%s""",
                    (account_id, agent_id, bar.symbol, bar.timeframe.value, bar.open_time_utc),
                ).fetchone()
                expected = values[5:]
                actual = tuple(
                    _value(old, name, index)
                    for index, name in enumerate((
                        "open", "high", "low", "close", "tick_volume", "spread",
                        "real_volume", "is_complete", "captured_at_utc",
                    ))
                )
                if old is None or actual != expected:
                    raise PersistenceIntegrityError(
                        f"immutable market bar changed: {bar.symbol} {bar.timeframe.value} "
                        f"{bar.open_time_utc.isoformat()}"
                    )
                unchanged += 1
            db.commit()
            return {"received": len(unique), "inserted": inserted, "unchanged": unchanged}
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
