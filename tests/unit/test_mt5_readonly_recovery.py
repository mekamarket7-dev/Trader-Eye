from types import SimpleNamespace

import pytest

from trader_eye_agent.broker import BrokerConnectionError
from trader_eye_agent.mt5.adapter import MetaTrader5ReadOnlyAdapter
from trader_eye_agent.supervisor import run_supervised


class FakeMT5:
    def __init__(self, initialize_results=(True, True), connected=True):
        self.initialize_results = list(initialize_results)
        self.connected = connected
        self.initialize_calls = 0
        self.shutdown_calls = 0

    def initialize(self):
        self.initialize_calls += 1
        return self.initialize_results.pop(0)

    def terminal_info(self):
        return SimpleNamespace(connected=self.connected)

    def last_error(self):
        return (1, "fixture error")

    def shutdown(self):
        self.shutdown_calls += 1
        self.connected = False


def test_read_only_mt5_adapter_detects_disconnect_and_reinitializes():
    module = FakeMT5()
    adapter = MetaTrader5ReadOnlyAdapter(module)
    adapter.connect()
    assert adapter.is_connected() is True
    assert not hasattr(adapter, "order_send")
    module.connected = False
    assert adapter.is_connected() is False

    module.connected = True
    adapter.connect()
    assert module.initialize_calls == 2
    assert adapter.is_connected() is True
    adapter.close()
    assert module.shutdown_calls == 1
    assert adapter.is_connected() is False


def test_read_only_mt5_adapter_closes_failed_initialization():
    module = FakeMT5(initialize_results=(True,), connected=False)
    adapter = MetaTrader5ReadOnlyAdapter(module)
    with pytest.raises(BrokerConnectionError, match="connection is down"):
        adapter.connect()
    assert module.shutdown_calls == 1
    assert adapter.is_connected() is False


def test_supervisor_recovers_after_transient_broker_failure_with_bounded_backoff():
    class Runtime:
        def __init__(self):
            self.calls = 0

        def capture_once(self):
            self.calls += 1
            if self.calls == 1:
                raise BrokerConnectionError("terminal disconnected")
            return {"status": "healthy"}

    class StopAfterSecondWait:
        def __init__(self):
            self.waits = []

        def is_set(self):
            return False

        def wait(self, timeout=None):
            self.waits.append(timeout)
            return len(self.waits) >= 2

    runtime = Runtime()
    stop = StopAfterSecondWait()
    snapshots = []
    errors = []
    cycles = run_supervised(
        runtime,
        stop_event=stop,
        on_snapshot=snapshots.append,
        on_error=errors.append,
        interval_seconds=1,
        max_backoff_seconds=4,
    )
    assert cycles == 1
    assert runtime.calls == 2
    assert len(errors) == 1
    assert snapshots == [{"status": "healthy"}]
    assert stop.waits == [2, 1]
