import pytest

from trader_eye_agent.supervisor import run_supervised


class FakeStopSignal:
    def __init__(self, waits_before_stop=1):
        self.waits_before_stop = waits_before_stop
        self.waits = []
        self.stopped = False

    def is_set(self):
        return self.stopped

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if len(self.waits) >= self.waits_before_stop:
            self.stopped = True
            return True
        return False


class FakeRuntime:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def capture_once(self):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_supervisor_captures_until_stop_and_uses_configured_interval():
    runtime = FakeRuntime([{"cycle": 1}, {"cycle": 2}])
    stop = FakeStopSignal(waits_before_stop=2)
    snapshots = []
    errors = []

    cycles = run_supervised(
        runtime, stop_event=stop, on_snapshot=snapshots.append, on_error=errors.append,
        interval_seconds=10, max_backoff_seconds=60,
    )

    assert cycles == 2
    assert runtime.calls == 2
    assert snapshots == [{"cycle": 1}, {"cycle": 2}]
    assert errors == []
    assert stop.waits == [10, 10]


def test_supervisor_retries_failures_with_bounded_exponential_backoff():
    runtime = FakeRuntime([RuntimeError("MT5 unavailable"), {"cycle": 2}, {"cycle": 3}])
    stop = FakeStopSignal(waits_before_stop=3)
    snapshots = []
    errors = []

    cycles = run_supervised(
        runtime, stop_event=stop, on_snapshot=snapshots.append, on_error=errors.append,
        interval_seconds=5, max_backoff_seconds=20,
    )

    assert cycles == 2
    assert runtime.calls == 3
    assert len(errors) == 1
    assert snapshots == [{"cycle": 2}, {"cycle": 3}]
    assert stop.waits == [10, 5, 5]


def test_supervisor_keeps_running_when_cloud_callback_fails():
    runtime = FakeRuntime([{"cycle": 1}, {"cycle": 2}])
    stop = FakeStopSignal(waits_before_stop=2)
    sent = []
    errors = []

    def send(snapshot):
        sent.append(snapshot)
        if snapshot["cycle"] == 1:
            raise RuntimeError("cloud response lost")

    cycles = run_supervised(
        runtime, stop_event=stop, on_snapshot=send, on_error=errors.append,
        interval_seconds=3, max_backoff_seconds=12,
    )

    assert cycles == 2
    assert len(errors) == 1
    assert sent == [{"cycle": 1}, {"cycle": 2}]
    assert stop.waits == [6, 3]


def test_supervisor_rejects_invalid_timing():
    runtime = FakeRuntime([])
    stop = FakeStopSignal()
    with pytest.raises(ValueError, match="interval_seconds"):
        run_supervised(
            runtime, stop_event=stop, on_snapshot=lambda _: None, on_error=lambda _: None,
            interval_seconds=0,
        )
