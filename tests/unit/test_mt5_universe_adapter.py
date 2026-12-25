from types import SimpleNamespace
from trader_eye_agent.broker import BrokerConnectionError
from trader_eye_agent.mt5.adapter import MetaTrader5ReadOnlyAdapter


class FakeSymbolCatalog:
    SYMBOL_TRADE_MODE_DISABLED = 0

    def __init__(self, rows):
        self.rows = rows

    def initialize(self):
        return True

    def terminal_info(self):
        return SimpleNamespace(connected=True)

    def symbols_get(self):
        return self.rows

    def last_error(self):
        return (-1, "catalog unavailable")

    def shutdown(self):
        pass


def test_adapter_discovers_only_enabled_fx_and_metals():
    rows = [
        SimpleNamespace(name="EURUSD.a", currency_base="EUR", currency_profit="USD",
                         path="Forex\\Majors", description="Euro vs US Dollar", trade_mode=4),
        SimpleNamespace(name="XAUUSD.raw", currency_base="XAU", currency_profit="USD",
                         path="Metals\\Gold", description="Gold vs US Dollar", trade_mode=4),
        SimpleNamespace(name="BTCUSD", currency_base="BTC", currency_profit="USD",
                         path="Crypto", description="Bitcoin", trade_mode=4),
        SimpleNamespace(name="EURJPY", currency_base="EUR", currency_profit="JPY",
                         path="Forex\\Crosses", description="Euro vs Yen", trade_mode=0),
    ]
    adapter = MetaTrader5ReadOnlyAdapter(FakeSymbolCatalog(rows))
    adapter.connect()
    found = adapter.discover_fx_and_metals()
    assert [(item.symbol, item.asset_class) for item in found] == [
        ("EURUSD.a", "FX"), ("XAUUSD.raw", "METAL")
    ]
    adapter.close()


def test_adapter_fails_closed_when_broker_catalog_fails():
    adapter = MetaTrader5ReadOnlyAdapter(FakeSymbolCatalog(None))
    adapter.connect()
    try:
        import pytest
        with pytest.raises(BrokerConnectionError, match="symbols_get failed"):
            adapter.discover_fx_and_metals()
    finally:
        adapter.close()
