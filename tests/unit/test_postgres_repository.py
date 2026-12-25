from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest

from trader_eye_domain.history import DealSnapshot
from trader_eye_domain.models import (
    AccountSnapshot,
    OrderSnapshot,
    PositionSnapshot,
    QuoteSnapshot,
    SymbolSpec,
)
from trader_eye_persistence.postgres_repository import (
    PostgresBrokerSnapshotRepository,
    PersistenceIntegrityError,
    ReplayDetected,
    _secure_dsn,
)


NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


class Cursor:
    def __init__(self, row=None):
        self._row = row
        self.rowcount = 1 if row is not None else 0

    def fetchone(self):
        return self._row


class FakeConnection:
    def __init__(self, *, fail_on=None, reject_sequence=False):
        self.statements = []
        self.committed = False
        self.rolled_back = False
        self.closed = False
        self.fail_on = fail_on
        self.reject_sequence = reject_sequence
        self.health_row = {
            "role_name": "trader_eye_agent_test",
            "session_role_name": "trader_eye_agent_test",
            "mapped_agent_id": "test-agent",
            "mapped_account_id": "00000000-0000-0000-0000-000000000001",
            "can_set_backend_role": False,
            "backend_inherit_option": True,
            "backend_set_option": False,
            "backend_admin_option": False,
            "other_role_memberships": 0,
            "can_read_agent_principals": False,
            "can_write_agent_principals": False,
            "rolsuper": False,
            "rolbypassrls": False,
            "rolcreatedb": False,
            "rolcreaterole": False,
            "rolreplication": False,
            "role_can_login": True,
            "role_inherit": True,
            "backend_role_member": True,
            "schema_usage": True,
            "can_create_schema": False,
            "can_create_database": False,
            "no_table_delete": True,
            "can_select_accounts": True,
            "can_insert_accounts": True,
            "can_select_snapshots": True,
            "can_insert_snapshots": True,
            "can_select_risk_states": True,
            "can_insert_risk_states": True,
            "table_count": 17,
            "rls_count": 17,
        }

    def execute(self, query, params=()):
        self.statements.append((query, tuple(params)))
        if self.fail_on and self.fail_on in query:
            raise RuntimeError("simulated database failure")
        if "FROM pg_roles r" in query:
            return Cursor(self.health_row)
        if "INSERT INTO trader_eye.broker_accounts" in query:
            return Cursor({"id": "00000000-0000-0000-0000-000000000001"})
        if "SELECT MAX(" in query:
            return Cursor({"latest": None})
        if "RETURNING agent_id" in query:
            return Cursor(None if self.reject_sequence else {"agent_id": "agent-1"})
        if "RETURNING id" in query:
            return Cursor({"id": 1})
        return Cursor()

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def fixtures():
    account = AccountSnapshot(
        login=123456,
        server="Demo-Server",
        currency="USD",
        balance=Decimal("10000"),
        equity=Decimal("10000"),
        margin=Decimal("0"),
        margin_free=Decimal("10000"),
        leverage=100,
        captured_at_utc=NOW,
    )
    spec = SymbolSpec(
        symbol="EURUSD",
        digits=5,
        point=Decimal("0.00001"),
        tick_size=Decimal("0.00001"),
        tick_value=Decimal("1"),
        contract_size=Decimal("100000"),
        volume_min=Decimal("0.01"),
        volume_max=Decimal("100"),
        volume_step=Decimal("0.01"),
        trade_mode=4,
        captured_at_utc=NOW,
    )
    position = PositionSnapshot(
        ticket=101,
        symbol="EURUSD",
        side="BUY",
        volume=Decimal("0.10"),
        price_open=Decimal("1.10000"),
        stop_loss=Decimal("1.09500"),
        take_profit=Decimal("1.11000"),
        profit=Decimal("0"),
        time_utc=NOW,
    )
    order = OrderSnapshot(
        ticket=201,
        symbol="EURUSD",
        order_type="2",
        volume_initial=Decimal("0.10"),
        volume_current=Decimal("0.10"),
        price_open=Decimal("1.09000"),
        stop_loss=Decimal("1.08500"),
        take_profit=Decimal("1.10000"),
        time_setup_utc=NOW,
    )
    deal = DealSnapshot(
        ticket=301,
        order_ticket=201,
        position_id=101,
        symbol="EURUSD",
        deal_type="0",
        entry_type="0",
        volume=Decimal("0.10"),
        price=Decimal("1.10000"),
        commission=Decimal("-0.05"),
        swap=Decimal("0"),
        profit=Decimal("2.00"),
        fee=Decimal("0"),
        time_utc=NOW,
        time_msc=1000,
        magic=0,
        reason=0,
    )
    quote = QuoteSnapshot(
        symbol="EURUSD",
        bid=Decimal("1.10000"),
        ask=Decimal("1.10002"),
        time_msc=int(NOW.timestamp() * 1000),
        captured_at_utc=NOW,
    )
    return account, {"EURUSD": spec}, (position,), (order,), (deal,), (quote,)


def test_secure_dsn_adds_tls_and_rejects_plaintext():
    dsn = _secure_dsn("postgresql://runtime:secret@db.example.test:5432/postgres")
    assert parse_qs(urlsplit(dsn).query)["sslmode"] == ["require"]
    assert _secure_dsn(
        "postgresql://runtime:secret@db.example.test/postgres?sslmode=verify-full"
    ).endswith("sslmode=verify-full")
    with pytest.raises(ValueError, match="SSL mode"):
        _secure_dsn("postgresql://runtime:secret@db.example.test/postgres?sslmode=disable")


def test_snapshot_sync_persists_quotes_and_evidence_transactionally():
    connection = FakeConnection()
    account, specs, positions, orders, deals, quotes = fixtures()
    connected_agents = []

    def connect_agent(agent_id):
        connected_agents.append(agent_id)
        return connection

    repository = PostgresBrokerSnapshotRepository(
        agent_connection_factory=connect_agent, agent_ids=("agent-1",)
    )

    result = repository.sync_snapshot(
        account=account,
        symbol_specs=specs,
        positions=positions,
        orders=orders,
        deals=deals,
        quotes=quotes,
        history_complete=True,
        positions_complete=True,
        request_sequence=7,
        agent_id="agent-1",
        account_risk_state={
            "status": "READY",
            "policy_id": "demo-policy",
            "policy_version": 1,
            "reason_codes": [],
            "account_currency": "USD",
            "equity": "10000",
            "margin_utilization_fraction": "0",
            "daily_net_pnl": "0",
            "daily_loss_amount": "0",
            "daily_loss_fraction": "0",
            "drawdown_amount": "0",
            "drawdown_fraction": "0",
            "open_position_risk": "0",
            "remaining_daily_risk_capacity": "500",
            "remaining_drawdown_capacity": "1000",
            "remaining_open_risk_capacity": "200",
            "open_risk_by_symbol": [],
            "new_trade_risk_budget": "100",
            "open_positions": 1,
            "calculated_at_utc": NOW.isoformat(),
        },
        account_risk_state_status="READY",
    )

    assert connected_agents == ["agent-1"]
    assert result.account_id == "00000000-0000-0000-0000-000000000001"
    assert result.account_snapshot_inserted is True
    assert result.symbol_specs_inserted == 1
    assert result.quotes_inserted == 1
    assert result.positions_inserted == 1
    assert result.orders_upserted == 1
    assert result.order_observations_inserted == 1
    assert result.deals_inserted == 1
    assert result.risk_entries_inserted == 1
    assert result.risk_state_inserted is True
    assert connection.committed is True
    assert connection.rolled_back is False
    assert connection.closed is True
    sql = "\n".join(query for query, _ in connection.statements)
    assert "trader_eye.broker_accounts" in sql
    assert "trader_eye.account_snapshots" in sql
    assert "trader_eye.market_quotes" in sql
    assert "trader_eye.broker_positions" in sql
    assert "position_identifier" in sql
    assert "trader_eye.broker_deals" in sql
    assert "trader_eye.risk_ledger_entries" in sql
    assert "trader_eye.account_risk_states" in sql
    assert "remaining_open_risk_capacity" in sql
    assert "last_request_sequence" in sql
    assert "trader_eye.agent_heartbeats" in sql
    assert all("service_role" not in str(params) for _, params in connection.statements)


def test_sync_rolls_back_all_writes_on_database_failure():
    connection = FakeConnection(fail_on="INSERT INTO trader_eye.broker_deals")
    account, specs, positions, orders, deals, quotes = fixtures()
    repository = PostgresBrokerSnapshotRepository(lambda: connection)

    with pytest.raises(RuntimeError, match="simulated database failure"):
        repository.sync_snapshot(
            account=account,
            symbol_specs=specs,
            positions=positions,
            orders=orders,
            deals=deals,
            quotes=quotes,
            positions_complete=True,
        )

    assert connection.rolled_back is True
    assert connection.committed is False
    assert connection.closed is True


def test_duplicate_position_and_deal_tickets_are_rejected_before_connect():
    account, specs, positions, orders, deals, quotes = fixtures()
    called = False

    def connect():
        nonlocal called
        called = True
        return FakeConnection()

    repository = PostgresBrokerSnapshotRepository(connect)
    with pytest.raises(ValueError, match="duplicate position"):
        repository.sync_snapshot(
            account=account,
            symbol_specs=specs,
            positions=(positions[0], positions[0]),
            orders=orders,
            deals=deals,
            quotes=quotes,
            positions_complete=True,
        )
    with pytest.raises(ValueError, match="duplicate deal"):
        repository.sync_snapshot(
            account=account,
            symbol_specs=specs,
            positions=positions,
            orders=orders,
            deals=(deals[0], deals[0]),
            quotes=quotes,
            positions_complete=True,
        )
    assert called is False


def test_replayed_agent_sequence_rolls_back_the_snapshot_transaction():
    connection = FakeConnection(reject_sequence=True)
    account, specs, positions, orders, deals, quotes = fixtures()
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    with pytest.raises(ReplayDetected, match="already used or is out of order"):
        repository.sync_snapshot(
            account=account,
            symbol_specs=specs,
            positions=positions,
            orders=orders,
            deals=deals,
            quotes=quotes,
            positions_complete=True,
            request_sequence=7,
        )
    assert connection.rolled_back is True
    assert connection.committed is False


def test_incomplete_position_snapshot_is_rejected_before_database_connect():
    account, specs, positions, orders, deals, quotes = fixtures()
    called = False

    def connect():
        nonlocal called
        called = True
        return FakeConnection()

    repository = PostgresBrokerSnapshotRepository(connect)
    with pytest.raises(ValueError, match="incomplete open-position snapshot"):
        repository.sync_snapshot(
            account=account,
            symbol_specs=specs,
            positions=positions,
            orders=orders,
            deals=deals,
            quotes=quotes,
        )
    assert called is False


def test_unknown_mt5_deal_type_is_not_silently_classified_as_cash_flow():
    assert PostgresBrokerSnapshotRepository._deal_category("2") == "CASH_FLOW"
    assert PostgresBrokerSnapshotRepository._deal_category("7") == "NON_TRADING_COST"
    assert PostgresBrokerSnapshotRepository._deal_category("0") == "TRADING"
    assert PostgresBrokerSnapshotRepository._deal_category("999") == "OTHER"


def test_ledger_key_is_account_scoped_and_bounded():
    first = PostgresBrokerSnapshotRepository._ledger_key("account-a", 99)
    second = PostgresBrokerSnapshotRepository._ledger_key("account-b", 99)
    assert first != second
    assert len(first) <= 200


def test_postgres_repository_health_check_closes_connection():
    connection = FakeConnection()
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    assert repository.health_check() is True
    assert connection.closed is True
    assert connection.committed is False
    assert connection.rolled_back is False


def test_postgres_repository_health_check_propagates_database_failure():
    connection = FakeConnection(fail_on="FROM pg_roles r")
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    with pytest.raises(RuntimeError, match="simulated database failure"):
        repository.health_check()
    assert connection.closed is True


def test_postgres_repository_health_check_rejects_superuser_or_disabled_rls():
    connection = FakeConnection()
    connection.health_row["role_name"] = "postgres"
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    assert repository.health_check() is False
    assert connection.closed is True

    connection = FakeConnection()
    connection.health_row["rls_count"] = 14
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    assert repository.health_check() is False
    assert connection.closed is True


def test_postgres_repository_health_check_rejects_wrong_agent_mapping_or_set_role():
    connection = FakeConnection()
    connection.health_row["mapped_agent_id"] = "agent-b"
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    assert repository.health_check() is False

    connection = FakeConnection()
    connection.health_row["can_set_backend_role"] = True
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    assert repository.health_check() is False

    connection = FakeConnection()
    connection.health_row["mapped_account_id"] = None
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    assert repository.health_check() is False


def test_postgres_repository_health_check_rejects_database_or_delete_privileges():
    connection = FakeConnection()
    connection.health_row["can_create_database"] = True
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    assert repository.health_check() is False

    connection = FakeConnection()
    connection.health_row["no_table_delete"] = False
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    assert repository.health_check() is False


def test_safe_hold_risk_state_cannot_persist_nonzero_new_trade_budget():
    connection = FakeConnection()
    account, specs, positions, orders, deals, quotes = fixtures()
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    invalid_state = {
        "status": "SAFE_HOLD",
        "policy_id": "demo-policy",
        "policy_version": 1,
        "reason_codes": ["BROKER_HISTORY_INCOMPLETE"],
        "account_currency": "USD",
        "equity": "10000",
        "margin_utilization_fraction": "0",
        "daily_net_pnl": None,
        "daily_loss_amount": None,
        "daily_loss_fraction": None,
        "drawdown_amount": None,
        "drawdown_fraction": None,
        "open_position_risk": None,
        "remaining_daily_risk_capacity": None,
        "remaining_drawdown_capacity": None,
        "remaining_open_risk_capacity": None,
        "open_risk_by_symbol": None,
        "new_trade_risk_budget": "10",
        "open_positions": 1,
        "calculated_at_utc": NOW.isoformat(),
    }
    with pytest.raises(PersistenceIntegrityError, match="SAFE_HOLD"):
        repository.sync_snapshot(
            account=account,
            symbol_specs=specs,
            positions=positions,
            orders=orders,
            deals=deals,
            quotes=quotes,
            positions_complete=True,
            account_risk_state=invalid_state,
            account_risk_state_status="SAFE_HOLD",
        )
    assert connection.rolled_back is True
    assert connection.committed is False


def test_ready_risk_state_budget_cannot_exceed_drawdown_headroom():
    connection = FakeConnection()
    account, specs, positions, orders, deals, quotes = fixtures()
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    invalid_state = {
        "status": "READY",
        "policy_id": "demo-policy",
        "policy_version": 1,
        "reason_codes": [],
        "account_currency": "USD",
        "equity": "10000",
        "margin_utilization_fraction": "0",
        "daily_net_pnl": "0",
        "daily_loss_amount": "0",
        "daily_loss_fraction": "0",
        "drawdown_amount": "0",
        "drawdown_fraction": "0",
        "open_position_risk": "0",
        "remaining_daily_risk_capacity": "500",
        "remaining_drawdown_capacity": "50",
        "remaining_open_risk_capacity": "200",
        "open_risk_by_symbol": [],
        "new_trade_risk_budget": "100",
        "open_positions": 1,
        "calculated_at_utc": NOW.isoformat(),
    }
    with pytest.raises(PersistenceIntegrityError, match="READY account risk state"):
        repository.sync_snapshot(
            account=account,
            symbol_specs=specs,
            positions=positions,
            orders=orders,
            deals=deals,
            quotes=quotes,
            history_complete=True,
            positions_complete=True,
            account_risk_state=invalid_state,
            account_risk_state_status="READY",
        )
    assert connection.rolled_back is True


def test_postgres_health_check_requires_login_role_with_backend_membership():
    connection = FakeConnection()
    connection.health_row["role_can_login"] = False
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    assert repository.health_check() is False

    connection = FakeConnection()
    connection.health_row["backend_role_member"] = False
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    assert repository.health_check() is False


def test_ready_risk_state_budget_cannot_exceed_remaining_open_risk_capacity():
    connection = FakeConnection()
    account, specs, positions, orders, deals, quotes = fixtures()
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    risk_state = {
        "status": "READY",
        "policy_id": "demo-policy",
        "policy_version": 1,
        "reason_codes": [],
        "account_currency": "USD",
        "equity": "10000",
        "margin_utilization_fraction": "0",
        "daily_net_pnl": "0",
        "daily_loss_amount": "0",
        "daily_loss_fraction": "0",
        "drawdown_amount": "0",
        "drawdown_fraction": "0",
        "open_position_risk": "150",
        "remaining_daily_risk_capacity": "150",
        "remaining_drawdown_capacity": "850",
        "remaining_open_risk_capacity": "50",
        "open_risk_by_symbol": [["EURUSD", "150"]],
        "new_trade_risk_budget": "100",
        "open_positions": 1,
        "calculated_at_utc": NOW.isoformat(),
    }
    with pytest.raises(
        PersistenceIntegrityError, match="READY account risk state requires complete"
    ):
        repository.sync_snapshot(
            account=account,
            symbol_specs=specs,
            positions=positions,
            orders=orders,
            deals=deals,
            quotes=quotes,
            history_complete=True,
            positions_complete=True,
            account_risk_state=risk_state,
            account_risk_state_status="READY",
        )
    assert connection.committed is False


def test_ready_risk_state_rejects_symbol_exposure_that_does_not_sum_to_total_open_risk():
    connection = FakeConnection()
    account, specs, positions, orders, deals, quotes = fixtures()
    repository = PostgresBrokerSnapshotRepository(lambda: connection)
    risk_state = {
        "status": "READY",
        "policy_id": "demo-policy",
        "policy_version": 1,
        "reason_codes": [],
        "account_currency": "USD",
        "equity": "10000",
        "margin_utilization_fraction": "0",
        "daily_net_pnl": "0",
        "daily_loss_amount": "0",
        "daily_loss_fraction": "0",
        "drawdown_amount": "0",
        "drawdown_fraction": "0",
        "open_position_risk": "150",
        "remaining_daily_risk_capacity": "150",
        "remaining_drawdown_capacity": "850",
        "remaining_open_risk_capacity": "50",
        "open_risk_by_symbol": [["EURUSD", "100"]],
        "new_trade_risk_budget": "50",
        "open_positions": 1,
        "calculated_at_utc": NOW.isoformat(),
    }
    with pytest.raises(PersistenceIntegrityError, match="does not sum to open-position risk"):
        repository.sync_snapshot(
            account=account,
            symbol_specs=specs,
            positions=positions,
            orders=orders,
            deals=deals,
            quotes=quotes,
            history_complete=True,
            positions_complete=True,
            account_risk_state=risk_state,
            account_risk_state_status="READY",
        )
    assert connection.committed is False
