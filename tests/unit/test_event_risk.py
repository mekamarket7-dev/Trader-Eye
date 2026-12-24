from datetime import datetime, timedelta, timezone

from trader_eye_domain.event_risk import (
    EventRiskStatus,
    ScheduledMarketEvent,
    evaluate_event_risk,
)


NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def test_event_gate_blocks_high_impact_only_with_fresh_qualified_source():
    event = ScheduledMarketEvent(
        "cpi-us-001", "qualified-calendar", ("EURUSD",), "HIGH",
        NOW + timedelta(minutes=10), "CONFIRMED",
    )
    report = evaluate_event_risk(
        symbol="EURUSD", events=(event,), feed_source="qualified-calendar",
        feed_source_qualified=True, fetched_at_utc=NOW - timedelta(minutes=1),
        now_utc=NOW,
    )
    assert report.status is EventRiskStatus.BLACKOUT
    assert report.decision_role == "BLOCK_NEW_ENTRIES"


def test_event_gate_fails_closed_on_unqualified_or_stale_calendar():
    unqualified = evaluate_event_risk(
        symbol="EURUSD", events=(), feed_source="unknown",
        feed_source_qualified=False, fetched_at_utc=NOW, now_utc=NOW,
    )
    stale = evaluate_event_risk(
        symbol="EURUSD", events=(), feed_source="qualified-calendar",
        feed_source_qualified=True, fetched_at_utc=NOW - timedelta(hours=1),
        now_utc=NOW,
    )
    assert unqualified.status is EventRiskStatus.UNKNOWN
    assert stale.status is EventRiskStatus.UNKNOWN


def test_event_gate_ignores_cancelled_and_unrelated_events():
    events = (
        ScheduledMarketEvent(
            "cancelled", "qualified-calendar", ("EURUSD",), "HIGH",
            NOW + timedelta(minutes=5), "CANCELLED",
        ),
        ScheduledMarketEvent(
            "other-pair", "qualified-calendar", ("USDJPY",), "HIGH",
            NOW + timedelta(minutes=5), "CONFIRMED",
        ),
    )
    report = evaluate_event_risk(
        symbol="EURUSD", events=events, feed_source="qualified-calendar",
        feed_source_qualified=True, fetched_at_utc=NOW, now_utc=NOW,
    )
    assert report.status is EventRiskStatus.CLEAR
