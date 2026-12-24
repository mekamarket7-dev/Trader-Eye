from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from trader_eye_agent.broker import BrokerConnectionError
from trader_eye_agent.mt5.adapter import MetaTrader5ReadOnlyAdapter
from trader_eye_domain.market_data import BarTimeframe


class FakeMT5Bars:
    TIMEFRAME_M5 = 5

    def __init__(self, rows):
        self.rows = rows

    def initialize(self): return True
    def terminal_info(self): return SimpleNamespace(connected=True)
    def last_error(self): return (-1, "mock rates error")
    def copy_rates_range(self, symbol, timeframe, start, end):
        self.request = (symbol, timeframe, start, end)
        return self.rows
    def shutdown(self): pass


def test_mt5_adapter_returns_only_closed_sorted_ohlc_bars():
    now = datetime.now(timezone.utc)
    earlier = int((now - timedelta(minutes=15)).timestamp())
    later = int((now - timedelta(minutes=10)).timestamp())
    forming = int((now - timedelta(minutes=2)).timestamp())
    rows = [
        {"time": forming, "open": 1.1, "high": 1.11, "low": 1.09, "close": 1.105,
         "tick_volume": 200, "spread": 15, "real_volume": 0},
        {"time": later, "open": 1.1, "high": 1.11, "low": 1.09, "close": 1.105,
         "tick_volume": 100, "spread": 12, "real_volume": 0},
        {"time": earlier, "open": 1.0, "high": 1.01, "low": 0.99, "close": 1.005,
         "tick_volume": 90, "spread": 10, "real_volume": 0},
    ]
    module = FakeMT5Bars(rows)
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    bars = adapter.history_bars(
        "EURUSD", BarTimeframe.M5, now - timedelta(hours=1), now,
    )
    assert [item.open_time_utc.timestamp() for item in bars] == [earlier, later]
    assert bars[0].tick_volume == 90
    assert bars[0].real_volume == 0
    assert module.request[1] == module.TIMEFRAME_M5
    adapter.close()


def test_mt5_adapter_does_not_treat_none_rates_as_empty_history():
    module = FakeMT5Bars(None)
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    with pytest.raises(BrokerConnectionError, match="copy_rates_range"):
        adapter.history_bars(
            "EURUSD", BarTimeframe.M5,
            datetime.now(timezone.utc) - timedelta(hours=1), datetime.now(timezone.utc),
        )
    adapter.close()
