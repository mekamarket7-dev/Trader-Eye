"""Conservative multi-timeframe evidence alignment without majority voting."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Sequence

from trader_eye_domain.market_data import BarTimeframe


class MultiTimeframeStatus(StrEnum):
    ALIGNED = "ALIGNED"
    PARTIAL = "PARTIAL"
    CONFLICT = "CONFLICT"
    NEUTRAL = "NEUTRAL"
    INCOMPLETE = "INCOMPLETE"
    STALE = "STALE"
    FUTURE_DATA = "FUTURE_DATA"


@dataclass(frozen=True, slots=True)
class TimeframeEvidence:
    timeframe: BarTimeframe
    direction: str
    status: str
    as_of_utc: datetime
    valid_for_seconds: int
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MultiTimeframeReport:
    status: MultiTimeframeStatus
    direction: str | None
    ready_timeframes: tuple[str, ...]
    directional_timeframes: tuple[str, ...]
    neutral_timeframes: tuple[str, ...]
    conflicting_timeframes: tuple[str, ...]
    evidence: tuple[str, ...]
    decision_role: str
    as_of_utc: datetime


def evaluate_multi_timeframe(
    evidence: Sequence[TimeframeEvidence],
    *,
    now_utc: datetime,
    required_timeframes: tuple[BarTimeframe, ...] = (),
    max_future_skew_seconds: int = 2,
) -> MultiTimeframeReport:
    if now_utc.tzinfo is None or now_utc.utcoffset() != timezone.utc.utcoffset(now_utc):
        raise ValueError("now_utc must be normalized to UTC")
    if type(max_future_skew_seconds) is not int or max_future_skew_seconds < 0:
        raise ValueError("max_future_skew_seconds must be a non-negative integer")
    frames = [item.timeframe for item in evidence]
    if len(frames) != len(set(frames)):
        raise ValueError("duplicate timeframe evidence is not allowed")
    if len(evidence) < 2:
        return _report(
            MultiTimeframeStatus.INCOMPLETE, None, (), (), (), (),
            ("AT_LEAST_TWO_TIMEFRAMES_REQUIRED",), "WAIT_INCOMPLETE", now_utc,
        )
    missing = set(required_timeframes) - set(frames)
    if missing:
        return _report(
            MultiTimeframeStatus.INCOMPLETE, None, (), (), (), (),
            ("REQUIRED_TIMEFRAME_MISSING",), "WAIT_INCOMPLETE", now_utc,
        )
    ready: list[TimeframeEvidence] = []
    for item in evidence:
        if item.as_of_utc.tzinfo is None or (
            item.as_of_utc.utcoffset() != timezone.utc.utcoffset(item.as_of_utc)
        ):
            raise ValueError("timeframe evidence timestamps must be normalized to UTC")
        if type(item.valid_for_seconds) is not int or item.valid_for_seconds <= 0:
            raise ValueError("valid_for_seconds must be a positive integer")
        age = (now_utc - item.as_of_utc).total_seconds()
        if age < -max_future_skew_seconds:
            return _report(
                MultiTimeframeStatus.FUTURE_DATA, None, (), (), (), (),
                ("TIMEFRAME_EVIDENCE_FROM_FUTURE",), "WAIT_FUTURE_DATA", now_utc,
            )
        if age > item.valid_for_seconds:
            return _report(
                MultiTimeframeStatus.STALE, None, (), (), (), (),
                (f"STALE_TIMEFRAME:{item.timeframe.value}",), "WAIT_STALE_DATA", now_utc,
            )
        if item.status != "READY" or item.direction not in {
            "BULLISH", "BEARISH", "NEUTRAL"
        }:
            return _report(
                MultiTimeframeStatus.INCOMPLETE, None, (), (), (), (),
                (f"TIMEFRAME_NOT_READY:{item.timeframe.value}",),
                "WAIT_INCOMPLETE", now_utc,
            )
        ready.append(item)
    bullish = tuple(item.timeframe.value for item in ready if item.direction == "BULLISH")
    bearish = tuple(item.timeframe.value for item in ready if item.direction == "BEARISH")
    neutral = tuple(item.timeframe.value for item in ready if item.direction == "NEUTRAL")
    if bullish and bearish:
        return _report(
            MultiTimeframeStatus.CONFLICT, None,
            tuple(item.timeframe.value for item in ready), bullish + bearish, neutral,
            bullish + bearish,
            ("BULLISH_AND_BEARISH_TIMEFRAME_EVIDENCE_CONFLICT",),
            "WAIT_CONFLICT", now_utc,
        )
    directional = bullish or bearish
    direction = "BULLISH" if bullish else "BEARISH" if bearish else None
    if direction is None:
        status, role = MultiTimeframeStatus.NEUTRAL, "WAIT_NEUTRAL"
    elif len(directional) >= 2 and not neutral:
        status, role = MultiTimeframeStatus.ALIGNED, "CONTEXT_ONLY"
    else:
        status, role = MultiTimeframeStatus.PARTIAL, "WAIT_PARTIAL_ALIGNMENT"
    return _report(
        status, direction, tuple(item.timeframe.value for item in ready),
        tuple(directional), neutral, (),
        (f"READY_TIMEFRAMES={len(ready)}", f"DIRECTIONAL_TIMEFRAMES={len(directional)}",
         f"NEUTRAL_TIMEFRAMES={len(neutral)}", "NO_MAJORITY_VOTING"),
        role, now_utc,
    )


def _report(
    status: MultiTimeframeStatus,
    direction: str | None,
    ready: tuple[str, ...],
    directional: tuple[str, ...],
    neutral: tuple[str, ...],
    conflicting: tuple[str, ...],
    evidence: tuple[str, ...],
    role: str,
    now_utc: datetime,
) -> MultiTimeframeReport:
    return MultiTimeframeReport(
        status, direction, ready, directional, neutral, conflicting,
        evidence, role, now_utc,
    )
