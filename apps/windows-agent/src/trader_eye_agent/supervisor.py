"""Resilient foreground supervisor for the Windows Agent read-only runtime."""
from __future__ import annotations

import math
from typing import Any, Callable, Protocol


class StopSignal(Protocol):
    def is_set(self) -> bool: ...
    def wait(self, timeout: float | None = None) -> bool: ...


class SnapshotRuntime(Protocol):
    def capture_once(self) -> dict[str, Any]: ...


def run_supervised(
    runtime: SnapshotRuntime,
    *,
    stop_event: StopSignal,
    on_snapshot: Callable[[dict[str, Any]], None],
    on_error: Callable[[Exception], None],
    interval_seconds: float = 15.0,
    max_backoff_seconds: float = 60.0,
) -> int:
    """Capture continuously, retry failures with bounded exponential backoff.

    The caller owns the stop signal and installs OS signal handlers. Every
    capture is independently journaled by ReadOnlyAgentRuntime. A callback
    failure (including an unconfirmed Cloud sync) never erases that evidence.
    """
    if not math.isfinite(interval_seconds) or interval_seconds <= 0:
        raise ValueError("interval_seconds must be finite and positive")
    if not math.isfinite(max_backoff_seconds) or max_backoff_seconds < interval_seconds:
        raise ValueError("max_backoff_seconds must be finite and >= interval_seconds")

    cycles = 0
    delay = interval_seconds
    while not stop_event.is_set():
        try:
            snapshot = runtime.capture_once()
            cycles += 1
            on_snapshot(snapshot)
            delay = interval_seconds
        except Exception as exc:
            on_error(exc)
            delay = min(max(delay * 2, interval_seconds), max_backoff_seconds)
        if stop_event.wait(delay):
            break
    return cycles
