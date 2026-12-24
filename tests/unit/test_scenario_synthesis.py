from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_domain.scenario import (
    AgentEvidence,
    AgentOutcome,
    EvidenceQuality,
    ScenarioStatus,
    synthesize_scenario,
)


NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def agent(agent_id, school, group, direction="BULLISH", *, age=0, regime_fit=True):
    return AgentEvidence(
        agent_id=agent_id,
        school=school,
        outcome=AgentOutcome.READY,
        direction=direction,
        independence_group=group,
        regime="TRENDING",
        regime_fit=regime_fit,
        source_quality=EvidenceQuality.HIGH,
        as_of_utc=NOW - timedelta(seconds=age),
        valid_for_seconds=600,
        model_version="fixture-v1",
        evidence=("confirmed structure",),
        counter_evidence=("nearby resistance",),
        invalidation_price=Decimal("1.095"),
        source_ids=(f"source:{group}",),
    )


def test_scenario_requires_independent_evidence_and_preserves_counter_evidence():
    report = synthesize_scenario(
        (agent("pa", "PRICE_ACTION", "price"), agent("elliott", "ELLIOTT", "wave")),
        active_regime="TRENDING",
        now_utc=NOW,
        required_schools=("PRICE_ACTION", "ELLIOTT"),
    )
    assert report.status is ScenarioStatus.CANDIDATE
    assert report.direction == "BULLISH"
    assert len(report.independent_groups) == 2
    assert report.counter_evidence == (
        "pa:nearby resistance", "elliott:nearby resistance"
    )
    assert report.confidence_status == "NOT_AGGREGATED_OR_CALIBRATED"
    assert report.decision_role == "CONTEXT_ONLY"


def test_scenario_does_not_majority_vote_or_double_count_same_source():
    same_source = synthesize_scenario(
        (agent("a", "PA", "price"), agent("b", "SMC", "price")),
        active_regime="TRENDING", now_utc=NOW,
    )
    conflict = synthesize_scenario(
        (
            agent("a", "PA", "price", "BULLISH"),
            agent("b", "MACRO", "macro", "BEARISH"),
            agent("c", "WYCKOFF", "wyckoff", "BULLISH"),
        ),
        active_regime="TRENDING", now_utc=NOW,
    )
    overlapping = synthesize_scenario(
        (
            agent("a", "PA", "price"),
            replace(agent("b", "SMC", "macro"), source_ids=("source:price",)),
        ),
        active_regime="TRENDING", now_utc=NOW,
    )
    assert same_source.status is ScenarioStatus.WAIT_INSUFFICIENT_INDEPENDENCE
    assert overlapping.status is ScenarioStatus.WAIT_INSUFFICIENT_INDEPENDENCE
    assert conflict.status is ScenarioStatus.WAIT_CONFLICT
    assert conflict.direction is None


def test_scenario_fails_closed_on_stale_missing_or_wrong_regime_evidence():
    stale = synthesize_scenario(
        (agent("a", "PA", "price", age=700), agent("b", "EW", "wave")),
        active_regime="TRENDING", now_utc=NOW,
    )
    missing = synthesize_scenario(
        (agent("a", "PA", "price"), agent("b", "EW", "wave")),
        active_regime="TRENDING", now_utc=NOW,
        required_schools=("PA", "MACRO"),
    )
    wrong_regime = synthesize_scenario(
        (agent("a", "PA", "price", regime_fit=False),),
        active_regime="TRENDING", now_utc=NOW,
    )
    assert stale.status is ScenarioStatus.WAIT_STALE
    assert missing.status is ScenarioStatus.WAIT_REQUIRED_SCHOOL
    assert wrong_regime.status is ScenarioStatus.WAIT_NO_EVIDENCE
