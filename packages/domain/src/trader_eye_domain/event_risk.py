"""Freshness- and source-qualified scheduled-event blackout gate."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Sequence


class EventRiskStatus(StrEnum):
    CLEAR = "CLEAR"
    CAUTION = "CAUTION"
    BLACKOUT = "BLACKOUT"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ScheduledMarketEvent:
    event_id: str
    source: str
    affected_symbols: tuple[str, ...]
    impact: str
    scheduled_at_utc: datetime
    state: str = "CONFIRMED"


@dataclass(frozen=True, slots=True)
class EventRiskReport:
    status: EventRiskStatus
    symbol: str
    matching_events: tuple[ScheduledMarketEvent, ...]
    reason_codes: tuple[str, ...]
    feed_source: str | None
    feed_age_seconds: int | None
    decision_role: str
    evaluated_at_utc: datetime


def evaluate_event_risk(
    *,
    symbol: str,
    events: Sequence[ScheduledMarketEvent],
    feed_source: str | None,
    feed_source_qualified: bool,
    fetched_at_utc: datetime | None,
    now_utc: datetime,
    max_feed_age_seconds: int = 900,
    pre_event_seconds: int = 1800,
    post_event_seconds: int = 900,
    blocked_impacts: tuple[str, ...] = ("HIGH",),
) -> EventRiskReport:
    if not symbol or symbol != symbol.upper():
        raise ValueError("symbol must be a non-empty uppercase broker symbol")
    for value, name in (
        (now_utc, "now_utc"),
        (fetched_at_utc, "fetched_at_utc"),
    ):
        if value is not None and (
            value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value)
        ):
            raise ValueError(f"{name} must be normalized to UTC")
    if max_feed_age_seconds <= 0 or pre_event_seconds < 0 or post_event_seconds < 0:
        raise ValueError("event freshness and blackout windows are invalid")
    if not feed_source or not feed_source.strip() or not feed_source_qualified or fetched_at_utc is None:
        return _unknown(symbol, feed_source, None, now_utc, "EVENT_FEED_NOT_QUALIFIED")
    age = (now_utc - fetched_at_utc).total_seconds()
    if age < 0:
        return _unknown(symbol, feed_source, int(age), now_utc, "EVENT_FEED_FROM_FUTURE")
    if age > max_feed_age_seconds:
        return _unknown(symbol, feed_source, int(age), now_utc, "EVENT_FEED_STALE")

    seen: set[str] = set()
    matching: list[ScheduledMarketEvent] = []
    for event in events:
        if (
            not event.event_id.strip() or not event.source.strip()
            or event.event_id in seen
        ):
            return _unknown(symbol, feed_source, int(age), now_utc, "EVENT_IDENTITY_INVALID")
        seen.add(event.event_id)
        if event.source != feed_source:
            return _unknown(symbol, feed_source, int(age), now_utc, "MIXED_EVENT_SOURCES")
        if event.scheduled_at_utc.tzinfo is None or (
            event.scheduled_at_utc.utcoffset() != timezone.utc.utcoffset(event.scheduled_at_utc)
        ):
            return _unknown(symbol, feed_source, int(age), now_utc, "EVENT_TIMESTAMP_INVALID")
        if event.impact not in {"HIGH", "MEDIUM", "LOW"}:
            return _unknown(symbol, feed_source, int(age), now_utc, "EVENT_IMPACT_INVALID")
        if event.state not in {"SCHEDULED", "CONFIRMED", "CANCELLED", "COMPLETED"}:
            return _unknown(symbol, feed_source, int(age), now_utc, "EVENT_STATE_INVALID")
        if event.state in {"CANCELLED", "COMPLETED"} or symbol not in event.affected_symbols:
            continue
        start = event.scheduled_at_utc - timedelta(seconds=pre_event_seconds)
        end = event.scheduled_at_utc + timedelta(seconds=post_event_seconds)
        if start <= now_utc <= end:
            matching.append(event)
    blocked = tuple(item for item in matching if item.impact in blocked_impacts)
    if blocked:
        status, reasons, role = (
            EventRiskStatus.BLACKOUT, ("HIGH_IMPACT_EVENT_IN_BLACKOUT_WINDOW",),
            "BLOCK_NEW_ENTRIES",
        )
    elif matching:
        status, reasons, role = (
            EventRiskStatus.CAUTION, ("MEDIUM_OR_LOW_IMPACT_EVENT_IN_WINDOW",),
            "CONTEXT_ONLY",
        )
    else:
        status, reasons, role = EventRiskStatus.CLEAR, ("NO_MATCHING_EVENT_IN_WINDOW",), "CLEAR"
    return EventRiskReport(
        status, symbol, tuple(matching), reasons, feed_source, int(age), role, now_utc,
    )


def _unknown(
    symbol: str,
    source: str | None,
    age: int | None,
    now_utc: datetime,
    reason: str,
) -> EventRiskReport:
    return EventRiskReport(
        EventRiskStatus.UNKNOWN, symbol, (), (reason,), source, age,
        "WAIT_EVENT_RISK_UNKNOWN", now_utc,
    )
