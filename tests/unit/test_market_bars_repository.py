from datetime import datetime, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_persistence.market_bars_repository import PostgresMarketBarsRepository
from trader_eye_persistence.postgres_repository import PersistenceIntegrityError


NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
ACCOUNT_ID = "00000000-0000-0000-0000-000000000001"


class Cursor:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, *, existing_bar=None, account=True):
        self.existing_bar = existing_bar
        self.account = account
        self.statements = []
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def execute(self, query, params=()):
        self.statements.append((query, tuple(params)))
        if "SELECT id FROM trader_eye.broker_accounts" in query:
            return Cursor({"id": ACCOUNT_ID} if self.account else None)
        if "INSERT INTO trader_eye.agent_heartbeats" in query:
            return Cursor({"agent_id": "agent-1"})
        if "INSERT INTO trader_eye.market_bars" in query:
            return Cursor(None if self.existing_bar is not None else {"id": 10})
        if "SELECT account_id,open,high,low,close,tick_volume,spread,real_volume" in query:
            return Cursor(self.existing_bar)
        return Cursor()

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def bar():
    return OHLCBar(
        symbol="EURUSD",
        timeframe=BarTimeframe.M5,
        open_time_utc=datetime(2026, 12, 24, 11, 50, tzinfo=timezone.utc),
        open=Decimal("1.10000"),
        high=Decimal("1.10100"),
        low=Decimal("1.09900"),
        close=Decimal("1.10050"),
        tick_volume=42,
        spread_points=12,
        real_volume=0,
        captured_at_utc=NOW,
    )


def sync(repository):
    return repository.sync_market_bars(
        account_login=123456,
        broker_server="Demo-Server",
        account_currency="USD",
        agent_id="agent-1",
        request_sequence=8,
        bars=(bar(),),
    )


def test_market_bar_repository_inserts_account_scoped_closed_bar_transactionally():
    connection = FakeConnection()
    repository = PostgresMarketBarsRepository(lambda: connection)
    result = sync(repository)
    assert result == {"received": 1, "inserted": 1, "unchanged": 0}
    assert connection.committed is True
    assert connection.rolled_back is False
    assert connection.closed is True
    sql = "\n".join(statement for statement, _ in connection.statements)
    assert "trader_eye.broker_accounts" in sql
    assert "trader_eye.agent_heartbeats" in sql
    assert "trader_eye.market_bars" in sql
    assert "account_id" in sql
    assert "ON CONFLICT DO NOTHING" in sql


def test_market_bar_repository_refuses_legacy_unscoped_row_reassignment():
    connection = FakeConnection(existing_bar={
        "account_id": None,
        "open": Decimal("1.10000"),
        "high": Decimal("1.10100"),
        "low": Decimal("1.09900"),
        "close": Decimal("1.10050"),
        "tick_volume": 42,
        "spread": 12,
        "real_volume": Decimal("0"),
        "is_complete": True,
        "captured_at_utc": NOW,
    })
    repository = PostgresMarketBarsRepository(lambda: connection)
    with pytest.raises(PersistenceIntegrityError, match="immutable market bar changed"):
        sync(repository)
    assert connection.committed is False
    assert connection.rolled_back is True
    assert connection.closed is True


def test_market_bar_repository_refuses_unregistered_account():
    connection = FakeConnection(account=False)
    repository = PostgresMarketBarsRepository(lambda: connection)
    with pytest.raises(PersistenceIntegrityError, match="not registered"):
        sync(repository)
    assert connection.rolled_back is True
    assert connection.closed is True
