from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from trader_eye_agent.broker import BrokerConnectionError
from trader_eye_agent.mt5.adapter import MetaTrader5ReadOnlyAdapter


class FakeMT5:
    def __init__(self, orders=(), deals=()) -> None:
        self.order_rows = orders
        self.deal_rows = deals
        self.initialized = False
        self.order_error = False
        self.deal_error = False

    def initialize(self):
        self.initialized = True
        return True

    def terminal_info(self):
        return SimpleNamespace(connected=True)

    def last_error(self):
        return (-1, "mock broker error")

    def history_orders_get(self, start, end):
        return None if self.order_error else self.order_rows

    def history_deals_get(self, start, end):
        return None if self.deal_error else self.deal_rows

    def shutdown(self):
        self.initialized = False


def _range():
    end = datetime(2026, 12, 24, tzinfo=timezone.utc)
    return end - timedelta(days=1), end


def test_historical_orders_are_sorted_and_zero_position_id_becomes_none():
    old = SimpleNamespace(
        ticket=20, position_id=0, symbol="EURUSD", type=2, state=4,
        volume_initial=Decimal("0.2"), volume_current=Decimal("0"),
        price_open=Decimal("1.1"), price_current=Decimal("1.1"),
        sl=Decimal("1.0"), tp=Decimal("1.2"), time_setup=100,
        time_done=110, time_setup_msc=100000, time_done_msc=110000,
    )
    newer = SimpleNamespace(**{**old.__dict__, "ticket": 21, "time_setup": 120,
                               "time_setup_msc": 120000})
    module = FakeMT5(orders=(newer, old))
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    start, end = _range()
    rows = adapter.history_orders(start, end)
    assert [row.ticket for row in rows] == [20, 21]
    assert rows[0].position_id is None
    assert rows[0].done_at_utc == datetime.fromtimestamp(110, timezone.utc)
    adapter.close()


def test_historical_deals_preserve_signed_costs_and_sort_by_broker_time():
    base = dict(
        order=50, position_id=60, symbol="XAUUSD", type=1, entry=1,
        volume=Decimal("0.1"), price=Decimal("2000.5"), commission=Decimal("-0.5"),
        swap=Decimal("-0.1"), profit=Decimal("4.2"), fee=Decimal("0"),
        time=200, time_msc=200000, magic=7, reason=0,
    )
    later = SimpleNamespace(ticket=2, **base)
    earlier = SimpleNamespace(ticket=1, **{**base, "time": 190, "time_msc": 190000})
    module = FakeMT5(deals=(later, earlier))
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    start, end = _range()
    rows = adapter.history_deals(start, end)
    assert [row.ticket for row in rows] == [1, 2]
    assert rows[0].commission == Decimal("-0.5")
    assert rows[0].order_ticket == 50
    adapter.close()


def test_history_api_error_is_not_misreported_as_empty_history():
    module = FakeMT5()
    module.deal_error = True
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    start, end = _range()
    with pytest.raises(BrokerConnectionError):
        adapter.history_deals(start, end)
    adapter.close()


def test_history_range_must_be_utc_and_ordered():
    module = FakeMT5()
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    start, end = _range()
    with pytest.raises(ValueError):
        adapter.history_orders(end, start)
    with pytest.raises(ValueError):
        adapter.history_deals(start.replace(tzinfo=None), end)
    adapter.close()
