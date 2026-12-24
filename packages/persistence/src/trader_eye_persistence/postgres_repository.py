"""Transactional, least-privilege persistence for the private Trader Eye schema."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Mapping, Protocol, Sequence, cast
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from trader_eye_domain.history import DealSnapshot, HistoricalOrderSnapshot
from trader_eye_domain.models import AccountSnapshot, OrderSnapshot, PositionSnapshot, QuoteSnapshot, SymbolSpec


class DatabaseConnection(Protocol):
    def execute(self, query: str, params: Sequence[Any] = ()) -> Any: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def close(self) -> None: ...


class PersistenceIntegrityError(RuntimeError):
    """Stored broker evidence conflicts with a previously accepted identity."""


class AccountIdentityConflict(PersistenceIntegrityError):
    """Broker account currency, account kind or enabled state conflicts."""


class OutOfOrderSnapshot(PersistenceIntegrityError):
    """A stale snapshot arrived after newer account state was committed."""


class ReplayDetected(PersistenceIntegrityError):
    """An agent request sequence was already accepted or arrived out of order."""


@dataclass(frozen=True, slots=True)
class BrokerSyncResult:
    account_id: str
    account_snapshot_inserted: bool
    symbol_specs_inserted: int
    quotes_inserted: int
    positions_inserted: int
    orders_upserted: int
    order_observations_inserted: int
    deals_inserted: int
    risk_entries_inserted: int


def _utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


def _json(value: Any) -> str:
    def encode(item: Any) -> Any:
        if isinstance(item, Decimal):
            return str(item)
        if isinstance(item, datetime):
            return item.isoformat()
        raise TypeError(f"unsupported JSON value: {type(item).__name__}")
    return json.dumps(value, default=encode, sort_keys=True, separators=(",", ":"))


def _value(row: Any, key: str, index: int = 0) -> Any:
    if row is None:
        return None
    return row.get(key) if isinstance(row, Mapping) else row[index]


def _secure_dsn(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
        raise ValueError("TRADER_EYE_DATABASE_URL must be a PostgreSQL URL")
    if not parsed.username or not parsed.password:
        raise ValueError("TRADER_EYE_DATABASE_URL must contain database credentials")
    query = parse_qs(parsed.query, keep_blank_values=True)
    mode = query.get("sslmode", ["require"])[-1].lower()
    if mode not in {"require", "verify-ca", "verify-full"}:
        raise ValueError("PostgreSQL SSL mode must be require, verify-ca, or verify-full")
    query["sslmode"] = [mode]
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query, doseq=True), parsed.fragment))


def _environment_connection() -> Callable[[], DatabaseConnection]:
    raw = os.environ.get("TRADER_EYE_DATABASE_URL", "").strip()
    if not raw:
        raise RuntimeError("TRADER_EYE_DATABASE_URL is not configured")
    dsn = _secure_dsn(raw)
    try:
        import psycopg  # type: ignore[import-not-found]
        from psycopg.rows import dict_row  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("Install PostgreSQL support with the [postgres] extra") from exc

    def connect() -> DatabaseConnection:
        return cast(
            DatabaseConnection,
            psycopg.connect(
                dsn, connect_timeout=8, application_name="trader-eye-cloud-core", row_factory=dict_row
            ),
        )
    return connect


class PostgresBrokerSnapshotRepository:
    """Persist MT5 observations only; this class has no broker order methods."""

    CASH_FLOW_TYPES = frozenset({"2", "3", "5", "6"})
    NON_TRADING_COST_TYPES = frozenset({"4", "7", "8", "9", "10", "11", "12"})
    TRADING_TYPES = frozenset({"0", "1"})

    def __init__(
        self,
        connection_factory: Callable[[], DatabaseConnection] | None = None,
        *, broker_name: str = "MetaTrader 5",
    ) -> None:
        if not broker_name.strip():
            raise ValueError("broker_name is required")
        self._connect = connection_factory or _environment_connection()
        self._broker_name = broker_name.strip()

    def health_check(self) -> bool:
        """Verify the configured database login can establish a TLS PostgreSQL session."""
        db = self._connect()
        try:
            row = db.execute(
                """
                SELECT current_user AS role_name, r.rolsuper, r.rolbypassrls,
                       r.rolcreatedb, r.rolcreaterole, r.rolreplication,
                       has_schema_privilege(current_user, 'trader_eye', 'USAGE') AS schema_usage,
                       has_schema_privilege(current_user, 'trader_eye', 'CREATE') AS can_create_schema,
                       has_database_privilege(current_user, current_database(), 'CREATE') AS can_create_database,
                       has_table_privilege(current_user, 'trader_eye.broker_accounts', 'SELECT') AS can_select_accounts,
                       has_table_privilege(current_user, 'trader_eye.broker_accounts', 'INSERT') AS can_insert_accounts,
                       has_table_privilege(current_user, 'trader_eye.account_snapshots', 'SELECT') AS can_select_snapshots,
                       has_table_privilege(current_user, 'trader_eye.account_snapshots', 'INSERT') AS can_insert_snapshots,
                       (SELECT count(*) FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname = 'trader_eye' AND c.relkind = 'r') AS table_count,
                       (SELECT count(*) FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname = 'trader_eye' AND c.relkind = 'r'
                          AND c.relrowsecurity) AS rls_count,
                       (SELECT bool_and(
                            NOT has_table_privilege(current_user, c.oid, 'DELETE')
                        ) FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname = 'trader_eye' AND c.relkind = 'r') AS no_table_delete
                FROM pg_roles r
                WHERE r.rolname = current_user
                """
            ).fetchone()
            return bool(
                row is not None
                and _value(row, "role_name") == "trader_eye_runtime"
                and _value(row, "rolsuper") is False
                and _value(row, "rolbypassrls") is False
                and _value(row, "rolcreatedb") is False
                and _value(row, "rolcreaterole") is False
                and _value(row, "rolreplication") is False
                and _value(row, "can_create_schema") is False
                and _value(row, "can_create_database") is False
                and _value(row, "no_table_delete") is True
                and _value(row, "schema_usage") is True
                and _value(row, "can_select_accounts") is True
                and _value(row, "can_insert_accounts") is True
                and _value(row, "can_select_snapshots") is True
                and _value(row, "can_insert_snapshots") is True
                and int(_value(row, "table_count") or 0) > 0
                and _value(row, "rls_count") == _value(row, "table_count")
            )
        finally:
            db.close()

    def sync_snapshot(
        self,
        *,
        account: AccountSnapshot,
        symbol_specs: Mapping[str, SymbolSpec],
        positions: tuple[PositionSnapshot, ...],
        orders: tuple[OrderSnapshot, ...],
        deals: tuple[DealSnapshot, ...],
        quotes: tuple[QuoteSnapshot, ...] = (),
        historical_orders: tuple[HistoricalOrderSnapshot, ...] = (),
        account_kind: str = "UNKNOWN",
        observed_at_utc: datetime | None = None,
        agent_id: str = "cloud-core",
        agent_version: str = "unknown",
        operating_mode: str = "READ_ONLY",
        system_state: str = "SNAPSHOTTING",
        history_complete: bool = False,
        positions_complete: bool = False,
        request_sequence: int | None = None,
    ) -> BrokerSyncResult:
        observed = observed_at_utc or account.captured_at_utc
        _utc(observed, "observed_at_utc")
        if observed < account.captured_at_utc:
            raise ValueError("observed_at_utc cannot precede account snapshot")
        if account_kind not in {"DEMO", "LIVE", "UNKNOWN"}:
            raise ValueError("account_kind must be DEMO, LIVE, or UNKNOWN")
        if not agent_id.strip() or not agent_version.strip():
            raise ValueError("agent identity and version are required")
        if not positions_complete:
            raise ValueError("refusing to persist an incomplete open-position snapshot")
        if request_sequence is not None and (type(request_sequence) is not int or request_sequence <= 0):
            raise ValueError("request_sequence must be a positive integer")
        if any(key != spec.symbol for key, spec in symbol_specs.items()):
            raise ValueError("symbol_specs keys must match SymbolSpec.symbol")
        for records, label in ((positions, "position"), (orders, "order"), (deals, "deal")):
            if len({item.ticket for item in records}) != len(records):
                raise ValueError(f"duplicate {label} ticket in broker snapshot")
        if len({(item.symbol, item.time_msc) for item in quotes}) != len(quotes):
            raise ValueError("duplicate quote source timestamp in broker snapshot")

        fingerprint_data = {
            "account": asdict(account),
            "specs": {key: asdict(item) for key, item in sorted(symbol_specs.items())},
            "positions": [asdict(x) for x in sorted(positions, key=lambda x: x.ticket)],
            "quotes": [asdict(x) for x in sorted(quotes, key=lambda x: (x.symbol, x.time_msc))],
            "orders": [asdict(x) for x in sorted(orders, key=lambda x: x.ticket)],
            "historical_orders": [asdict(x) for x in sorted(historical_orders, key=lambda x: x.ticket)],
            "deals": [asdict(x) for x in sorted(deals, key=lambda x: x.ticket)],
            "history_complete": history_complete,
            "positions_complete": positions_complete,
        }
        fingerprint = hashlib.sha256(_json(fingerprint_data).encode()).hexdigest()
        db = self._connect()
        try:
            db.execute("BEGIN")
            account_row = db.execute(
                """INSERT INTO trader_eye.broker_accounts
                   (broker_name,server_name,login_id,account_currency,account_kind,is_enabled,last_seen_at_utc,metadata)
                   VALUES (%s,%s,%s,%s,%s,true,%s,%s::jsonb)
                   ON CONFLICT (broker_name,server_name,login_id) DO UPDATE SET
                     last_seen_at_utc=GREATEST(trader_eye.broker_accounts.last_seen_at_utc,EXCLUDED.last_seen_at_utc),
                     account_kind=CASE WHEN trader_eye.broker_accounts.account_kind='UNKNOWN'
                                       THEN EXCLUDED.account_kind ELSE trader_eye.broker_accounts.account_kind END
                   WHERE trader_eye.broker_accounts.is_enabled=true
                     AND trader_eye.broker_accounts.account_currency=EXCLUDED.account_currency
                     AND (trader_eye.broker_accounts.account_kind='UNKNOWN'
                       OR EXCLUDED.account_kind='UNKNOWN'
                       OR trader_eye.broker_accounts.account_kind=EXCLUDED.account_kind)
                   RETURNING id""",
                (self._broker_name, account.server, account.login, account.currency, account_kind,
                 observed, _json({"integration": "MT5"})),
            ).fetchone()
            if account_row is None:
                raise AccountIdentityConflict("account disabled or immutable account identity changed")
            account_id = str(_value(account_row, "id"))

            if request_sequence is not None:
                reservation = db.execute(
                    """INSERT INTO trader_eye.agent_heartbeats
                       (agent_id,account_id,agent_version,operating_mode,system_state,last_seen_at_utc,
                        last_request_sequence,payload)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                       ON CONFLICT (agent_id) DO UPDATE SET
                         last_request_sequence=EXCLUDED.last_request_sequence
                       WHERE trader_eye.agent_heartbeats.last_request_sequence < EXCLUDED.last_request_sequence
                       RETURNING agent_id""",
                    (agent_id, account_id, agent_version, operating_mode, system_state, observed,
                     request_sequence, _json({"request_sequence_reserved": request_sequence})),
                ).fetchone()
                if reservation is None:
                    raise ReplayDetected("agent request sequence was already used or is out of order")

            snap = db.execute(
                """INSERT INTO trader_eye.account_snapshots
                   (account_id,captured_at_utc,balance,equity,margin,margin_free,leverage,source,raw_payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,'MT5',%s::jsonb)
                   ON CONFLICT (account_id,captured_at_utc) DO NOTHING RETURNING id""",
                (account_id, account.captured_at_utc, account.balance, account.equity,
                 account.margin, account.margin_free, account.leverage,
                 _json({"snapshot_fingerprint": fingerprint})),
            ).fetchone()
            if snap is None:
                old = db.execute(
                    "SELECT raw_payload FROM trader_eye.account_snapshots WHERE account_id=%s AND captured_at_utc=%s",
                    (account_id, account.captured_at_utc),
                ).fetchone()
                payload = _value(old, "raw_payload")
                if isinstance(payload, str):
                    payload = json.loads(payload)
                if not isinstance(payload, Mapping) or payload.get("snapshot_fingerprint") != fingerprint:
                    raise PersistenceIntegrityError("account snapshot timestamp reused with different evidence")

            latest = db.execute(
                "SELECT MAX(captured_at_utc) AS latest FROM trader_eye.account_snapshots WHERE account_id=%s",
                (account_id,),
            ).fetchone()
            latest_time = _value(latest, "latest")
            if latest_time is not None and account.captured_at_utc < latest_time:
                raise OutOfOrderSnapshot("account snapshot is older than persisted state")

            specs_count = 0
            for spec in symbol_specs.values():
                row = db.execute(
                    """INSERT INTO trader_eye.symbol_specs
                       (account_id,symbol,digits,point_size,tick_size,tick_value,contract_size,
                        volume_min,volume_max,volume_step,trade_mode,observed_at_utc)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (account_id,symbol,observed_at_utc) DO NOTHING RETURNING id""",
                    (account_id, spec.symbol, spec.digits, spec.point, spec.tick_size, spec.tick_value,
                     spec.contract_size, spec.volume_min, spec.volume_max, spec.volume_step,
                     spec.trade_mode, spec.captured_at_utc),
                ).fetchone()
                specs_count += int(row is not None)

            quotes_count = 0
            for quote in quotes:
                source_time = datetime.fromtimestamp(quote.time_msc / 1000, tz=timezone.utc)
                row = db.execute(
                    """INSERT INTO trader_eye.market_quotes
                       (source_id,symbol,bid,ask,source_time_utc,captured_at_utc,source_time_msc)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (source_id,symbol,source_time_utc) DO NOTHING RETURNING id""",
                    (agent_id, quote.symbol, quote.bid, quote.ask, source_time,
                     quote.captured_at_utc, quote.time_msc),
                ).fetchone()
                quotes_count += int(row is not None)

            db.execute(
                "UPDATE trader_eye.broker_positions SET is_open=false "
                "WHERE account_id=%s AND is_open=true AND observed_at_utc < %s",
                (account_id, observed),
            )
            positions_count = 0
            for pos in positions:
                row = db.execute(
                    """INSERT INTO trader_eye.broker_positions
                       (account_id,ticket,position_identifier,symbol,side,volume,price_open,stop_loss,
                        take_profit,profit,opened_at_utc,observed_at_utc,is_open,raw_payload)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s::jsonb)
                       ON CONFLICT (account_id,ticket,observed_at_utc) DO NOTHING RETURNING id""",
                    (account_id, pos.ticket, pos.position_identifier, pos.symbol, pos.side, pos.volume,
                     pos.price_open, pos.stop_loss, pos.take_profit, pos.profit, pos.time_utc,
                     observed, _json(asdict(pos))),
                ).fetchone()
                positions_count += int(row is not None)

            orders_count = observations_count = 0
            order_rows = [
                (x.ticket, x.symbol, x.order_type, "ACTIVE", x.volume_initial, x.volume_current,
                 x.price_open, x.stop_loss, x.take_profit, x.time_setup_utc, None, asdict(x))
                for x in orders
            ] + [
                (x.ticket, x.symbol, x.order_type, x.state, x.volume_initial, x.volume_current,
                 x.price_open, x.stop_loss, x.take_profit, x.setup_at_utc, x.done_at_utc, asdict(x))
                for x in historical_orders
            ]
            for ticket, symbol, order_type, state, volume_initial, volume_current, price_open, sl, tp, setup, done_at, payload in order_rows:
                order_values = (account_id, ticket, symbol, order_type, state, volume_initial,
                                volume_current, price_open, sl, tp, setup, done_at, observed, _json(payload))
                db.execute(
                    """INSERT INTO trader_eye.broker_orders
                       (account_id,ticket,symbol,order_type,order_state,volume_initial,volume_current,
                        price_open,stop_loss,take_profit,setup_at_utc,done_at_utc,observed_at_utc,raw_payload)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                       ON CONFLICT (account_id,ticket) DO UPDATE SET
                        symbol=EXCLUDED.symbol,order_type=EXCLUDED.order_type,order_state=EXCLUDED.order_state,
                        volume_initial=EXCLUDED.volume_initial,volume_current=EXCLUDED.volume_current,
                        price_open=EXCLUDED.price_open,stop_loss=EXCLUDED.stop_loss,take_profit=EXCLUDED.take_profit,
                        setup_at_utc=EXCLUDED.setup_at_utc,done_at_utc=EXCLUDED.done_at_utc,
                        observed_at_utc=EXCLUDED.observed_at_utc,raw_payload=EXCLUDED.raw_payload""",
                    order_values,
                )
                orders_count += 1
                obs = db.execute(
                    """INSERT INTO trader_eye.broker_order_observations
                       (account_id,ticket,observed_at_utc,order_state,volume_current,raw_payload)
                       VALUES (%s,%s,%s,%s,%s,%s::jsonb)
                       ON CONFLICT (account_id,ticket,observed_at_utc) DO NOTHING RETURNING id""",
                    (account_id, ticket, observed, state, volume_current, _json(payload)),
                ).fetchone()
                observations_count += int(obs is not None)

            deals_count = risk_count = 0
            for deal in deals:
                deal_values = (account_id, deal.ticket, deal.order_ticket, deal.position_id, deal.symbol,
                               deal.deal_type, deal.entry_type, deal.volume, deal.price, deal.commission,
                               deal.swap, deal.profit, deal.fee, deal.time_utc, _json(asdict(deal)))
                inserted = db.execute(
                    """INSERT INTO trader_eye.broker_deals
                       (account_id,deal_ticket,order_ticket,position_id,symbol,deal_type,entry_type,
                        volume,price,commission,swap,profit,fee,occurred_at_utc,raw_payload)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                       ON CONFLICT (account_id,deal_ticket) DO NOTHING RETURNING id""",
                    deal_values,
                ).fetchone()
                if inserted is None:
                    old = db.execute(
                        """SELECT order_ticket,position_id,symbol,deal_type,entry_type,volume,price,
                                  commission,swap,profit,fee,occurred_at_utc FROM trader_eye.broker_deals
                           WHERE account_id=%s AND deal_ticket=%s""",
                        (account_id, deal.ticket),
                    ).fetchone()
                    deal_columns = ("order_ticket", "position_id", "symbol", "deal_type", "entry_type",
                                    "volume", "price", "commission", "swap", "profit", "fee", "occurred_at_utc")
                    deal_actual = tuple(_value(old, key, i) for i, key in enumerate(deal_columns))
                    if old is None or deal_actual != deal_values[2:14]:
                        raise PersistenceIntegrityError(f"immutable broker deal changed: {deal.ticket}")
                else:
                    deals_count += 1

                category = self._deal_category(deal.deal_type)
                key = self._ledger_key(account_id, deal.ticket)
                amount = deal.profit + deal.commission + deal.swap + deal.fee
                ledger = db.execute(
                    """INSERT INTO trader_eye.risk_ledger_entries
                       (account_id,idempotency_key,event_type,amount,currency,occurred_at_utc,source_reference,payload)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                       ON CONFLICT (idempotency_key) DO NOTHING RETURNING id""",
                    (account_id, key, category, amount, account.currency, deal.time_utc,
                     f"MT5_DEAL:{deal.ticket}", _json({"deal_ticket": deal.ticket})),
                ).fetchone()
                if ledger is not None:
                    risk_count += 1
                else:
                    old = db.execute(
                        "SELECT account_id,event_type,amount,currency,occurred_at_utc "
                        "FROM trader_eye.risk_ledger_entries WHERE idempotency_key=%s", (key,),
                    ).fetchone()
                    risk_columns = ("account_id", "event_type", "amount", "currency", "occurred_at_utc")
                    risk_actual = tuple(_value(old, name, i) for i, name in enumerate(risk_columns))
                    if old is not None and risk_actual[0] is not None:
                        risk_actual = (str(risk_actual[0]), *risk_actual[1:])
                    if old is None or risk_actual != (account_id, category, amount, account.currency, deal.time_utc):
                        raise PersistenceIntegrityError(f"risk entry conflicts with deal {deal.ticket}")

            db.execute(
                """INSERT INTO trader_eye.agent_heartbeats
                   (agent_id,account_id,agent_version,operating_mode,system_state,last_seen_at_utc,
                    last_request_sequence,payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                   ON CONFLICT (agent_id) DO UPDATE SET account_id=EXCLUDED.account_id,
                    agent_version=EXCLUDED.agent_version,operating_mode=EXCLUDED.operating_mode,
                    system_state=EXCLUDED.system_state,
                    last_seen_at_utc=GREATEST(trader_eye.agent_heartbeats.last_seen_at_utc,EXCLUDED.last_seen_at_utc),
                    last_request_sequence=GREATEST(trader_eye.agent_heartbeats.last_request_sequence,
                                                   EXCLUDED.last_request_sequence),
                    payload=EXCLUDED.payload""",
                (agent_id, account_id, agent_version, operating_mode, system_state, observed,
                 request_sequence or 0,
                 _json({"history_complete": history_complete, "positions_complete": positions_complete,
                        "request_sequence": request_sequence, "positions_seen": len(positions),
                        "quotes_seen": len(quotes), "orders_seen": orders_count,
                        "deals_seen": len(deals)})),
            )
            db.commit()
            return BrokerSyncResult(
                account_id, snap is not None, specs_count, quotes_count, positions_count,
                orders_count, observations_count, deals_count, risk_count,
            )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @classmethod
    def _deal_category(cls, deal_type: str) -> str:
        if deal_type in cls.CASH_FLOW_TYPES:
            return "CASH_FLOW"
        if deal_type in cls.NON_TRADING_COST_TYPES:
            return "NON_TRADING_COST"
        if deal_type in cls.TRADING_TYPES:
            return "TRADING"
        return "OTHER"

    @staticmethod
    def _ledger_key(account_id: str, ticket: int) -> str:
        account_hash = hashlib.sha256(account_id.encode()).hexdigest()[:24]
        return f"mt5:{account_hash}:deal:{ticket}"
