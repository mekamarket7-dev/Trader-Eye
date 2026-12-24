from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from trader_eye_agent.broker import BrokerConnectionError
from trader_eye_agent.mt5.adapter import MetaTrader5ReadOnlyAdapter


class FakeMT5:
    POSITION_TYPE_BUY = 0
    POSITION_TYPE_SELL = 1
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1

    def __init__(self, orders=(), deals=(), positions=()) -> None:
        self.order_rows = orders
        self.deal_rows = deals
        self.position_rows = positions
        self.symbol_info_value = None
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

    def positions_get(self):
        return self.position_rows

    def symbol_info(self, symbol):
        return self.symbol_info_value

    def history_orders_get(self, start, end):
        return None if self.order_error else self.order_rows

    def history_deals_get(self, start, end):
        return None if self.deal_error else self.deal_rows

    def order_calc_margin(self, order_type, symbol, volume, price):
        self.margin_request = (order_type, symbol, volume, price)
        return 1100.0 * volume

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


def test_non_trade_balance_deal_with_empty_symbol_is_preserved():
    row = SimpleNamespace(
        ticket=9, order=0, position_id=0, symbol="", type=2, entry=0,
        volume=Decimal("0"), price=Decimal("0"), commission=Decimal("0"),
        swap=Decimal("0"), profit=Decimal("250"), fee=Decimal("0"),
        time=210, time_msc=210000, magic=0, reason=0,
    )
    module = FakeMT5(deals=(row,))
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    start, end = _range()
    deals = adapter.history_deals(start, end)
    assert len(deals) == 1
    assert deals[0].symbol == ""
    assert deals[0].position_id is None
    assert deals[0].profit == Decimal("250")
    adapter.close()



def test_open_position_snapshot_preserves_distinct_mt5_position_identifier():
    row = SimpleNamespace(
        ticket=9001, identifier=7001, symbol="EURUSD", type=0,
        volume=Decimal("0.1"), price_open=Decimal("1.1"), sl=Decimal("1.09"),
        tp=Decimal("1.12"), profit=Decimal("2"), time=200,
    )
    adapter = MetaTrader5ReadOnlyAdapter(FakeMT5(positions=(row,)))
    adapter.connect()
    positions = adapter.positions()
    assert positions[0].ticket == 9001
    assert positions[0].position_identifier == 7001
    adapter.close()


def test_symbol_spec_uses_mt5_loss_side_tick_value_for_risk():
    module = FakeMT5()
    module.symbol_info_value = SimpleNamespace(
        digits=5, point=Decimal("0.00001"), trade_tick_size=Decimal("0.00001"),
        trade_tick_value=Decimal("1.25"), trade_tick_value_loss=Decimal("1.10"),
        trade_contract_size=Decimal("100000"), volume_min=Decimal("0.01"),
        volume_max=Decimal("100"), volume_step=Decimal("0.01"), trade_mode=4,
    )
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    spec = adapter.symbol_spec("EURUSD")
    assert spec.tick_value == Decimal("1.10")
    adapter.close()


def test_missing_mt5_loss_side_tick_value_fails_closed_in_symbol_spec():
    module = FakeMT5()
    module.symbol_info_value = SimpleNamespace(
        digits=5, point=Decimal("0.00001"), trade_tick_size=Decimal("0.00001"),
        trade_tick_value=Decimal("1.25"),
        trade_contract_size=Decimal("100000"), volume_min=Decimal("0.01"),
        volume_max=Decimal("100"), volume_step=Decimal("0.01"), trade_mode=4,
    )
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    spec = adapter.symbol_spec("EURUSD")
    assert spec.tick_value == Decimal("0")
    adapter.close()



def test_hypothetical_margin_uses_mt5_calculator_for_exact_volume_without_submission():
    module = FakeMT5()
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    margin = adapter.calculate_margin("EURUSD", "BUY", Decimal("0.20"), Decimal("1.1000"))
    assert margin == Decimal("220.0")
    assert module.margin_request == (module.ORDER_TYPE_BUY, "EURUSD", 0.2, 1.1)
    adapter.close()


def test_hypothetical_margin_api_failure_is_not_treated_as_zero():
    module = FakeMT5()
    module.order_calc_margin = lambda *_: None
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    with pytest.raises(BrokerConnectionError, match="order_calc_margin failed"):
        adapter.calculate_margin("EURUSD", "SELL", Decimal("0.10"), Decimal("1.1000"))
    adapter.close()



def test_active_and_historical_orders_preserve_mt5_magic_and_comment_tags():
    active = SimpleNamespace(
        ticket=90, symbol="EURUSD", type=2, volume_initial=Decimal("0.1"),
        volume_current=Decimal("0.1"), price_open=Decimal("1.1"),
        sl=Decimal("1.09"), tp=Decimal("1.12"), time_setup=200,
        magic=123456789, comment="TE1-aabbccddeeff001122334455",
    )
    historical = SimpleNamespace(
        ticket=91, position_id=0, symbol="EURUSD", type=2, state=4,
        volume_initial=Decimal("0.1"), volume_current=Decimal("0"),
        price_open=Decimal("1.1"), price_current=Decimal("1.1"),
        sl=Decimal("1.09"), tp=Decimal("1.12"), time_setup=200,
        time_done=210, time_setup_msc=200000, time_done_msc=210000,
        magic=123456789, comment="TE1-aabbccddeeff001122334455",
    )
    module = FakeMT5(orders=(historical,))
    module.orders_get = lambda: (active,)
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    active_rows = adapter.orders()
    start, end = _range()
    history_rows = adapter.history_orders(start, end)
    assert active_rows[0].magic == 123456789
    assert active_rows[0].comment.startswith("TE1-")
    assert history_rows[0].magic == 123456789
    assert history_rows[0].comment == active_rows[0].comment
    adapter.close()
