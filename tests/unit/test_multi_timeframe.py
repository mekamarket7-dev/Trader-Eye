from datetime import datetime, timedelta, timezone

from trader_eye_domain.market_data import BarTimeframe
from trader_eye_domain.multi_timeframe import (
    MultiTimeframeStatus,
    TimeframeEvidence,
    evaluate_multi_timeframe,
)


NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def evidence(frame, direction, *, age=0, status="READY"):
    return TimeframeEvidence(
        frame, direction, status, NOW - timedelta(seconds=age), 600,
        (f"{frame.value}:fixture",),
    )


def test_multi_timeframe_requires_unanimous_directional_alignment_not_majority():
    report = evaluate_multi_timeframe(
        (
            evidence(BarTimeframe.H4, "BULLISH"),
            evidence(BarTimeframe.H1, "BULLISH"),
            evidence(BarTimeframe.M15, "BULLISH"),
        ),
        now_utc=NOW,
        required_timeframes=(BarTimeframe.H4, BarTimeframe.H1, BarTimeframe.M15),
    )
    assert report.status is MultiTimeframeStatus.ALIGNED
    assert report.direction == "BULLISH"
    assert report.decision_role == "CONTEXT_ONLY"


def test_multi_timeframe_conflict_never_uses_majority_vote():
    report = evaluate_multi_timeframe(
        (
            evidence(BarTimeframe.H4, "BEARISH"),
            evidence(BarTimeframe.H1, "BULLISH"),
            evidence(BarTimeframe.M15, "BULLISH"),
        ),
        now_utc=NOW,
    )
    assert report.status is MultiTimeframeStatus.CONFLICT
    assert report.direction is None
    assert report.decision_role == "WAIT_CONFLICT"


def test_multi_timeframe_fails_closed_on_stale_or_missing_required_data():
    stale = evaluate_multi_timeframe(
        (evidence(BarTimeframe.H1, "BULLISH", age=700),
         evidence(BarTimeframe.M15, "BULLISH")),
        now_utc=NOW,
    )
    missing = evaluate_multi_timeframe(
        (evidence(BarTimeframe.H1, "BULLISH"),
         evidence(BarTimeframe.M15, "BULLISH")),
        now_utc=NOW,
        required_timeframes=(BarTimeframe.H4, BarTimeframe.H1),
    )
    assert stale.status is MultiTimeframeStatus.STALE
    assert missing.status is MultiTimeframeStatus.INCOMPLETE
