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
from trader_eye_persistence.secrets import read_secret_setting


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
    risk_state_inserted: bool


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


def _environment_agent_connections() -> tuple[
    Callable[[str], DatabaseConnection], tuple[str, ...]
]:
    """Load one restricted PostgreSQL URL per authenticated Agent ID."""
    raw = read_secret_setting(
        os.environ,
        "TRADER_EYE_AGENT_DATABASE_URLS_JSON",
        "TRADER_EYE_AGENT_DATABASE_URLS_JSON_FILE",
    )
    if not raw:
        raise RuntimeError("TRADER_EYE_AGENT_DATABASE_URLS_JSON is not configured")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("TRADER_EYE_AGENT_DATABASE_URLS_JSON must be valid JSON") from exc
    if not isinstance(parsed, dict) or not parsed:
        raise ValueError("Agent database URL configuration must be a non-empty JSON object")

    urls: dict[str, str] = {}
    for agent_id, value in parsed.items():
        if not isinstance(agent_id, str) or not agent_id.strip() or len(agent_id) > 100:
            raise ValueError("Agent database URL keys must be valid Agent IDs")
        if not isinstance(value, str) or not value:
            raise ValueError(f"Database URL for Agent {agent_id!r} must be a non-empty string")
        urls[agent_id] = _secure_dsn(value)

    try:
        import psycopg  # type: ignore[import-not-found]
        from psycopg.rows import dict_row  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("Install PostgreSQL support with the [postgres] extra") from exc

    def connect(agent_id: str) -> DatabaseConnection:
        dsn = urls.get(agent_id)
        if dsn is None:
            raise RuntimeError(f"No dedicated PostgreSQL identity is configured for Agent {agent_id!r}")
        return cast(
            DatabaseConnection,
            psycopg.connect(
                dsn,
                connect_timeout=8,
                application_name=f"trader-eye-cloud-core:{agent_id}",
                row_factory=dict_row,
            ),
        )

    return connect, tuple(sorted(urls))


class PostgresBrokerSnapshotRepository:
    """Persist MT5 observations only; this class has no broker order methods."""

    CASH_FLOW_TYPES = frozenset({"2", "3", "5", "6"})
    NON_TRADING_COST_TYPES = frozenset({"4", "7", "8", "9", "10", "11", "12"})
    TRADING_TYPES = frozenset({"0", "1"})

    def __init__(
        self,
        connection_factory: Callable[[], DatabaseConnection] | None = None,
        *,
        agent_connection_factory: Callable[[str], DatabaseConnection] | None = None,
        agent_ids: Sequence[str] | None = None,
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

    def health_check(self) -> bool:
        """Verify every configured Agent uses its own mapped PostgreSQL LOGIN principal."""
        if not self._configured_agent_ids:
            return False
        for agent_id in self._configured_agent_ids:
            db = self._connect_for_agent(agent_id)
            try:
                row = db.execute(
                    """
                    SELECT current_user AS role_name, session_user AS session_role_name,
                           trader_eye.current_agent_id() AS mapped_agent_id,
                           trader_eye.current_agent_account_id() AS mapped_account_id,
                           r.rolsuper, r.rolbypassrls, r.rolcreatedb, r.rolcreaterole,
                           r.rolreplication, r.rolcanlogin AS role_can_login,
                           r.rolinherit AS role_inherit,
                           pg_has_role(current_user, 'trader_eye_backend', 'MEMBER') AS backend_role_member,
                           pg_has_role(current_user, 'trader_eye_backend', 'SET') AS can_set_backend_role,
                           (SELECT am.inherit_option FROM pg_auth_members am
                            JOIN pg_roles parent_role ON parent_role.oid = am.roleid
                            WHERE am.member = r.oid AND parent_role.rolname = 'trader_eye_backend'
                            LIMIT 1) AS backend_inherit_option,
                           (SELECT am.set_option FROM pg_auth_members am
                            JOIN pg_roles parent_role ON parent_role.oid = am.roleid
                            WHERE am.member = r.oid AND parent_role.rolname = 'trader_eye_backend'
                            LIMIT 1) AS backend_set_option,
                           (SELECT am.admin_option FROM pg_auth_members am
                            JOIN pg_roles parent_role ON parent_role.oid = am.roleid
                            WHERE am.member = r.oid AND parent_role.rolname = 'trader_eye_backend'
                            LIMIT 1) AS backend_admin_option,
                           (SELECT count(*) FROM pg_auth_members am
                            WHERE am.member = r.oid
                              AND am.roleid <> (SELECT oid FROM pg_roles WHERE rolname = 'trader_eye_backend')
                           ) AS other_role_memberships,
                           has_table_privilege(current_user, 'trader_eye.agent_principals', 'SELECT')
                               AS can_read_agent_principals,
                           has_table_privilege(current_user, 'trader_eye.agent_principals', 'INSERT')
                               AS can_write_agent_principals,
                           has_schema_privilege(current_user, 'trader_eye', 'USAGE') AS schema_usage,
                           has_schema_privilege(current_user, 'trader_eye', 'CREATE') AS can_create_schema,
                           has_database_privilege(current_user, current_database(), 'CREATE') AS can_create_database,
                           has_table_privilege(current_user, 'trader_eye.broker_accounts', 'SELECT') AS can_select_accounts,
                           has_table_privilege(current_user, 'trader_eye.broker_accounts', 'INSERT') AS can_insert_accounts,
                           has_table_privilege(current_user, 'trader_eye.account_snapshots', 'SELECT') AS can_select_snapshots,
                           has_table_privilege(current_user, 'trader_eye.account_snapshots', 'INSERT') AS can_insert_snapshots,
                           has_table_privilege(current_user, 'trader_eye.account_risk_states', 'SELECT') AS can_select_risk_states,
                           has_table_privilege(current_user, 'trader_eye.account_risk_states', 'INSERT') AS can_insert_risk_states,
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
                valid = bool(
                    row is not None
                    and _value(row, "role_name") == _value(row, "session_role_name")
                    and _value(row, "mapped_agent_id") == agent_id
                    and _value(row, "mapped_account_id") is not None
                    and _value(row, "rolsuper") is False
                    and _value(row, "rolbypassrls") is False
                    and _value(row, "rolcreatedb") is False
                    and _value(row, "rolcreaterole") is False
                    and _value(row, "rolreplication") is False
                    and _value(row, "role_can_login") is True
                    and _value(row, "role_inherit") is True
                    and _value(row, "backend_role_member") is True
                    and _value(row, "can_set_backend_role") is False
                    and _value(row, "backend_inherit_option") is True
                    and _value(row, "backend_set_option") is False
                    and _value(row, "backend_admin_option") is False
                    and int(_value(row, "other_role_memberships") or 0) == 0
                    and _value(row, "can_read_agent_principals") is False
                    and _value(row, "can_write_agent_principals") is False
                    and _value(row, "can_create_schema") is False
                    and _value(row, "can_create_database") is False
                    and _value(row, "no_table_delete") is True
                    and _value(row, "schema_usage") is True
                    and _value(row, "can_select_accounts") is True
                    and _value(row, "can_insert_accounts") is True
                    and _value(row, "can_select_snapshots") is True
                    and _value(row, "can_insert_snapshots") is True
                    and _value(row, "can_select_risk_states") is True
                    and _value(row, "can_insert_risk_states") is True
                    and int(_value(row, "table_count") or 0) > 0
                    and _value(row, "rls_count") == _value(row, "table_count")
                )
                if not valid:
                    return False
            finally:
                db.close()
        return True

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
        account_risk_state: Mapping[str, Any] | None = None,
        account_risk_state_status: str = "SAFE_HOLD",
        account_risk_state_error: str | None = None,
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
        if account_risk_state_status not in {"READY", "SAFE_HOLD"}:
            raise ValueError("account_risk_state_status is invalid")
        if account_risk_state_error is not None and not isinstance(account_risk_state_error, str):
            raise ValueError("account_risk_state_error must be a string or null")
        if account_risk_state is None and account_risk_state_status == "READY":
            raise ValueError("READY account risk status requires a complete risk state")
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
            "account_risk_state": dict(account_risk_state) if account_risk_state is not None else None,
            "account_risk_state_status": account_risk_state_status,
            "account_risk_state_error": account_risk_state_error,
        }
        fingerprint = hashlib.sha256(_json(fingerprint_data).encode()).hexdigest()
        db = self._connect_for_agent(agent_id)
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

            risk_state_inserted = False
            if account_risk_state is not None:
                required_state_fields = {
                    "status", "policy_id", "policy_version", "reason_codes",
                    "account_currency", "equity", "margin_utilization_fraction",
                    "daily_net_pnl", "daily_loss_amount", "daily_loss_fraction",
                    "drawdown_amount", "drawdown_fraction", "open_position_risk",
                    "remaining_daily_risk_capacity", "remaining_drawdown_capacity",
                    "remaining_open_risk_capacity", "open_risk_by_symbol",
                    "new_trade_risk_budget", "open_positions", "calculated_at_utc",
                }
                state_payload = dict(account_risk_state)
                if set(state_payload) != required_state_fields:
                    raise ValueError("account risk state fields do not match the schema")
                state_status = state_payload["status"]
                policy_id = state_payload["policy_id"]
                policy_version = state_payload["policy_version"]
                currency = state_payload["account_currency"]
                reasons = state_payload["reason_codes"]
                open_positions = state_payload["open_positions"]
                if state_status not in {"READY", "SAFE_HOLD"} or state_status != account_risk_state_status:
                    raise ValueError("account risk state status is invalid or inconsistent")
                if not isinstance(policy_id, str) or not policy_id.strip():
                    raise ValueError("account risk policy_id is required")
                if type(policy_version) is not int or policy_version <= 0:
                    raise ValueError("account risk policy_version must be positive")
                if currency != account.currency:
                    raise PersistenceIntegrityError("account risk state currency differs from broker account")
                if not isinstance(reasons, (list, tuple)) or any(
                    not isinstance(reason, str) or not reason.strip() for reason in reasons
                ):
                    raise ValueError("account risk reason_codes must be non-empty strings")
                if type(open_positions) is not int or open_positions != len(positions):
                    raise PersistenceIntegrityError("account risk open-position count differs from broker snapshot")

                def risk_decimal(field: str, *, nullable: bool = False) -> Decimal | None:
                    raw = state_payload.get(field)
                    if raw is None and nullable:
                        return None
                    try:
                        parsed = Decimal(str(raw))
                    except Exception as exc:
                        raise ValueError(f"account risk {field} must be a decimal") from exc
                    if not parsed.is_finite():
                        raise ValueError(f"account risk {field} must be finite")
                    return parsed

                equity = risk_decimal("equity")
                margin_fraction = risk_decimal("margin_utilization_fraction")
                daily_net_pnl = risk_decimal("daily_net_pnl", nullable=True)
                daily_loss_amount = risk_decimal("daily_loss_amount", nullable=True)
                daily_loss_fraction = risk_decimal("daily_loss_fraction", nullable=True)
                drawdown_amount = risk_decimal("drawdown_amount", nullable=True)
                drawdown_fraction = risk_decimal("drawdown_fraction", nullable=True)
                open_position_risk = risk_decimal("open_position_risk", nullable=True)
                raw_symbol_risk = state_payload["open_risk_by_symbol"]
                symbol_risk_map: dict[str, Decimal] | None = None
                if raw_symbol_risk is not None:
                    if not isinstance(raw_symbol_risk, (list, tuple)):
                        raise ValueError("account risk open_risk_by_symbol must be a list")
                    symbol_risk_map = {}
                    for item in raw_symbol_risk:
                        if (
                            not isinstance(item, (list, tuple)) or len(item) != 2
                            or not isinstance(item[0], str) or not item[0]
                            or item[0] != item[0].upper()
                            or item[0] in symbol_risk_map
                        ):
                            raise ValueError("account risk symbol exposure entry is invalid")
                        try:
                            symbol_value = Decimal(str(item[1]))
                        except Exception as exc:
                            raise ValueError("account risk symbol exposure must be decimal") from exc
                        if not symbol_value.is_finite() or symbol_value < 0:
                            raise ValueError("account risk symbol exposure must be non-negative")
                        symbol_risk_map[item[0]] = symbol_value
                    if (
                        open_position_risk is not None
                        and sum(symbol_risk_map.values(), Decimal("0")) != open_position_risk
                    ):
                        raise PersistenceIntegrityError(
                            "account risk symbol exposure does not sum to open-position risk"
                        )
                remaining_capacity = risk_decimal("remaining_daily_risk_capacity", nullable=True)
                remaining_drawdown_capacity = risk_decimal("remaining_drawdown_capacity", nullable=True)
                remaining_open_risk_capacity = risk_decimal(
                    "remaining_open_risk_capacity", nullable=True
                )
                new_trade_budget = risk_decimal("new_trade_risk_budget")
                if equity != account.equity:
                    raise PersistenceIntegrityError("account risk equity differs from broker account")
                expected_margin_fraction = (
                    account.margin / account.equity if account.equity > 0 else Decimal("0")
                )
                if margin_fraction != expected_margin_fraction:
                    raise PersistenceIntegrityError("account risk margin utilization differs from broker account")
                for field, value in (
                    ("daily_loss_amount", daily_loss_amount),
                    ("daily_loss_fraction", daily_loss_fraction),
                    ("drawdown_amount", drawdown_amount),
                    ("drawdown_fraction", drawdown_fraction),
                    ("open_position_risk", open_position_risk),
                    ("remaining_daily_risk_capacity", remaining_capacity),
                    ("remaining_drawdown_capacity", remaining_drawdown_capacity),
                    ("remaining_open_risk_capacity", remaining_open_risk_capacity),
                ):
                    if value is not None and value < 0:
                        raise ValueError(f"account risk {field} cannot be negative")
                if new_trade_budget is None or new_trade_budget < 0:
                    raise ValueError("account risk new_trade_risk_budget cannot be negative")
                if state_status == "SAFE_HOLD" and (not reasons or new_trade_budget != 0):
                    raise PersistenceIntegrityError("SAFE_HOLD must include reasons and a zero new-trade budget")
                if state_status == "READY" and (
                    reasons or daily_net_pnl is None or daily_loss_amount is None
                    or daily_loss_fraction is None or drawdown_amount is None
                    or drawdown_fraction is None or open_position_risk is None
                    or remaining_capacity is None or remaining_drawdown_capacity is None
                    or remaining_open_risk_capacity is None or symbol_risk_map is None
                    or open_position_risk is None
                    or new_trade_budget == 0 or new_trade_budget > remaining_drawdown_capacity
                    or new_trade_budget > remaining_open_risk_capacity
                    or not history_complete or not positions_complete
                ):
                    raise PersistenceIntegrityError(
                        "READY account risk state requires complete history/positions, metrics and no reasons"
                    )
                calculated_at = state_payload["calculated_at_utc"]
                if isinstance(calculated_at, str):
                    calculated_at = datetime.fromisoformat(calculated_at)
                if not isinstance(calculated_at, datetime):
                    raise ValueError("account risk calculated_at_utc must be a timestamp")
                _utc(calculated_at, "account_risk_state.calculated_at_utc")
                risk_state_age = (observed - calculated_at).total_seconds()
                if risk_state_age < 0 or risk_state_age > 30:
                    raise OutOfOrderSnapshot("account risk state is not contemporaneous with broker snapshot")
                risk_hash = hashlib.sha256(_json(state_payload).encode()).hexdigest()
                risk_row = db.execute(
                    """INSERT INTO trader_eye.account_risk_states
                       (account_id,calculated_at_utc,policy_id,policy_version,status,reason_codes,
                        account_currency,equity,margin_utilization_fraction,daily_net_pnl,
                        daily_loss_amount,daily_loss_fraction,drawdown_amount,drawdown_fraction,
                        open_position_risk,remaining_daily_risk_capacity,remaining_drawdown_capacity,
                        remaining_open_risk_capacity,new_trade_risk_budget,open_positions,
                        source_agent_id,evidence_hash,payload)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                       ON CONFLICT (account_id,calculated_at_utc) DO NOTHING RETURNING id""",
                    (account_id, calculated_at, policy_id, policy_version, state_status, list(reasons),
                     currency, equity, margin_fraction, daily_net_pnl, daily_loss_amount,
                     daily_loss_fraction, drawdown_amount, drawdown_fraction, open_position_risk,
                     remaining_capacity, remaining_drawdown_capacity, remaining_open_risk_capacity,
                     new_trade_budget, open_positions, agent_id, risk_hash, _json(state_payload)),
                ).fetchone()
                if risk_row is None:
                    old_risk = db.execute(
                        """SELECT evidence_hash FROM trader_eye.account_risk_states
                           WHERE account_id=%s AND calculated_at_utc=%s""",
                        (account_id, calculated_at),
                    ).fetchone()
                    if _value(old_risk, "evidence_hash") != risk_hash:
                        raise PersistenceIntegrityError("account risk state timestamp reused with different evidence")
                else:
                    risk_state_inserted = True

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
                        "deals_seen": len(deals),
                        "account_risk_state_status": account_risk_state_status,
                        "account_risk_state_error": account_risk_state_error,
                        "account_risk_state_persisted": risk_state_inserted})),
            )
            db.commit()
            return BrokerSyncResult(
                account_id, snap is not None, specs_count, quotes_count, positions_count,
                orders_count, observations_count, deals_count, risk_count, risk_state_inserted,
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
