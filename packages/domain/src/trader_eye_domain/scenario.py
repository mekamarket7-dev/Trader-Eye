"""Evidence-first scenario synthesis; no majority voting and no trade execution."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Sequence


class AgentOutcome(StrEnum):
    READY = "READY"
    ABSTAIN = "ABSTAIN"
    ERROR = "ERROR"


class EvidenceQuality(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ScenarioStatus(StrEnum):
    CANDIDATE = "CANDIDATE"
    WAIT_NO_EVIDENCE = "WAIT_NO_EVIDENCE"
    WAIT_STALE = "WAIT_STALE"
    WAIT_CONFLICT = "WAIT_CONFLICT"
    WAIT_INSUFFICIENT_INDEPENDENCE = "WAIT_INSUFFICIENT_INDEPENDENCE"
    WAIT_REQUIRED_SCHOOL = "WAIT_REQUIRED_SCHOOL"
    WAIT_REGIME_MISMATCH = "WAIT_REGIME_MISMATCH"
    WAIT_LOW_QUALITY = "WAIT_LOW_QUALITY"
    WAIT_NEUTRAL_EVIDENCE = "WAIT_NEUTRAL_EVIDENCE"


@dataclass(frozen=True, slots=True)
class AgentEvidence:
    agent_id: str
    school: str
    outcome: AgentOutcome
    direction: str
    independence_group: str
    regime: str
    regime_fit: bool
    source_quality: EvidenceQuality
    as_of_utc: datetime
    valid_for_seconds: int
    model_version: str
    evidence: tuple[str, ...]
    counter_evidence: tuple[str, ...]
    invalidation_price: Decimal | None
    source_ids: tuple[str, ...] = ()
    confidence_calibrated: bool = False
    confidence: Decimal | None = None
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name, value in (
            ("agent_id", self.agent_id),
            ("school", self.school),
            ("independence_group", self.independence_group),
            ("regime", self.regime),
            ("model_version", self.model_version),
        ):
            if not value.strip():
                raise ValueError(f"{name} is required")
        if self.as_of_utc.tzinfo is None or (
            self.as_of_utc.utcoffset() != timezone.utc.utcoffset(self.as_of_utc)
        ):
            raise ValueError("agent evidence timestamp must be normalized to UTC")
        if type(self.valid_for_seconds) is not int or self.valid_for_seconds <= 0:
            raise ValueError("valid_for_seconds must be a positive integer")
        if self.outcome is AgentOutcome.READY:
            if self.direction not in {"BULLISH", "BEARISH", "NEUTRAL"}:
                raise ValueError("READY agent evidence requires a valid direction")
            if not self.evidence or not self.source_ids:
                raise ValueError("READY agent evidence requires evidence and source IDs")
            if len(self.source_ids) != len(set(self.source_ids)):
                raise ValueError("source IDs must be unique within an agent result")
            if self.direction in {"BULLISH", "BEARISH"}:
                if self.invalidation_price is None:
                    raise ValueError("directional agent evidence requires invalidation")
                if not self.invalidation_price.is_finite() or self.invalidation_price <= 0:
                    raise ValueError("invalidation price must be finite and positive")
        elif self.direction != "NONE":
            raise ValueError("ABSTAIN/ERROR evidence must use direction NONE")
        if self.confidence_calibrated:
            if self.confidence is None or not self.confidence.is_finite() or not (
                Decimal("0") <= self.confidence <= Decimal("1")
            ):
                raise ValueError("calibrated confidence must be between zero and one")
        elif self.confidence is not None:
            raise ValueError("uncalibrated evidence cannot carry a confidence value")


@dataclass(frozen=True, slots=True)
class ScenarioSynthesisReport:
    status: ScenarioStatus
    direction: str | None
    active_regime: str
    supporting_agents: tuple[str, ...]
    independent_groups: tuple[str, ...]
    evidence: tuple[str, ...]
    counter_evidence: tuple[str, ...]
    invalidation_levels: tuple[tuple[str, Decimal], ...]
    limitations: tuple[str, ...]
    confidence_status: str
    decision_role: str
    as_of_utc: datetime


def synthesize_scenario(
    agent_evidence: Sequence[AgentEvidence],
    *,
    active_regime: str,
    now_utc: datetime,
    required_schools: tuple[str, ...] = (),
    minimum_independent_groups: int = 2,
    max_future_skew_seconds: int = 2,
) -> ScenarioSynthesisReport:
    if not active_regime.strip():
        raise ValueError("active_regime is required")
    if now_utc.tzinfo is None or now_utc.utcoffset() != timezone.utc.utcoffset(now_utc):
        raise ValueError("now_utc must be normalized to UTC")
    if type(minimum_independent_groups) is not int or minimum_independent_groups < 2:
        raise ValueError("minimum_independent_groups must be at least two")
    if type(max_future_skew_seconds) is not int or max_future_skew_seconds < 0:
        raise ValueError("max_future_skew_seconds must be non-negative")
    agent_ids = [item.agent_id for item in agent_evidence]
    if len(agent_ids) != len(set(agent_ids)):
        raise ValueError("duplicate agent_id in scenario evidence")

    fresh: list[AgentEvidence] = []
    stale_agents: list[str] = []
    future_agents: list[str] = []
    for item in agent_evidence:
        age = (now_utc - item.as_of_utc).total_seconds()
        if age < -max_future_skew_seconds:
            future_agents.append(item.agent_id)
        elif age > item.valid_for_seconds:
            stale_agents.append(item.agent_id)
        elif item.outcome is AgentOutcome.READY:
            fresh.append(item)
    if future_agents or stale_agents:
        return _wait(
            ScenarioStatus.WAIT_STALE, active_regime, now_utc,
            ("FUTURE_AGENT_EVIDENCE=" + ",".join(future_agents),
             "STALE_AGENT_EVIDENCE=" + ",".join(stale_agents)),
            tuple(stale_agents + future_agents),
        )

    regime_fit = [item for item in fresh if item.regime == active_regime and item.regime_fit]
    regime_mismatch = [item.agent_id for item in fresh if item not in regime_fit]
    ready_schools = {item.school for item in regime_fit}
    missing_schools = set(required_schools) - ready_schools
    if missing_schools:
        return _wait(
            ScenarioStatus.WAIT_REQUIRED_SCHOOL, active_regime, now_utc,
            ("REQUIRED_SCHOOLS_MISSING=" + ",".join(sorted(missing_schools)),),
            tuple(regime_mismatch),
        )
    if not regime_fit:
        return _wait(
            ScenarioStatus.WAIT_NO_EVIDENCE, active_regime, now_utc,
            ("NO_FRESH_REGIME_FIT_AGENT_EVIDENCE",), tuple(regime_mismatch),
        )
    if any(item.source_quality is EvidenceQuality.LOW for item in regime_fit):
        return _wait(
            ScenarioStatus.WAIT_LOW_QUALITY, active_regime, now_utc,
            ("LOW_QUALITY_EVIDENCE_CANNOT_SUPPORT_A_SCENARIO",),
            tuple(item.agent_id for item in regime_fit),
        )
    directions = {item.direction for item in regime_fit}
    directional = [item for item in regime_fit if item.direction in {"BULLISH", "BEARISH"}]
    if len(directions.intersection({"BULLISH", "BEARISH"})) > 1:
        return _wait(
            ScenarioStatus.WAIT_CONFLICT, active_regime, now_utc,
            ("OPPOSING_DIRECTIONAL_EVIDENCE_REMAINS_UNRESOLVED",),
            tuple(item.agent_id for item in regime_fit),
        )
    if any(item.direction == "NEUTRAL" for item in regime_fit):
        return _wait(
            ScenarioStatus.WAIT_NEUTRAL_EVIDENCE, active_regime, now_utc,
            ("NEUTRAL_EVIDENCE_PREVENTS_DIRECTIONAL_CONFLUENCE",),
            tuple(item.agent_id for item in regime_fit),
        )
    if not directional:
        return _wait(
            ScenarioStatus.WAIT_NO_EVIDENCE, active_regime, now_utc,
            ("NO_DIRECTIONAL_EVIDENCE",), tuple(item.agent_id for item in regime_fit),
        )
    source_groups: dict[str, str] = {}
    for item in directional:
        for source_id in item.source_ids:
            prior_group = source_groups.setdefault(source_id, item.independence_group)
            if prior_group != item.independence_group:
                return _wait(
                    ScenarioStatus.WAIT_INSUFFICIENT_INDEPENDENCE, active_regime, now_utc,
                    ("SAME_SOURCE_ID_CANNOT_COUNT_AS_INDEPENDENT_EVIDENCE",),
                    tuple(agent.agent_id for agent in directional),
                )
    groups = tuple(sorted({item.independence_group for item in directional}))
    if len(groups) < minimum_independent_groups:
        return _wait(
            ScenarioStatus.WAIT_INSUFFICIENT_INDEPENDENCE, active_regime, now_utc,
            (f"INDEPENDENT_GROUPS={len(groups)}",
             f"REQUIRED_INDEPENDENT_GROUPS={minimum_independent_groups}"),
            tuple(item.agent_id for item in directional),
        )
    direction = directional[0].direction
    return ScenarioSynthesisReport(
        ScenarioStatus.CANDIDATE, direction, active_regime,
        tuple(item.agent_id for item in directional), groups,
        tuple(f"{item.agent_id}:{claim}" for item in directional for claim in item.evidence),
        tuple(f"{item.agent_id}:{claim}" for item in directional for claim in item.counter_evidence),
        tuple(
            (item.agent_id, item.invalidation_price)
            for item in directional if item.invalidation_price is not None
        ),
        tuple(
            limitation for item in directional for limitation in item.limitations
        ) + ("SCENARIO_IS_NOT_AN_ORDER_OR_PROBABILITY_ESTIMATE",),
        "NOT_AGGREGATED_OR_CALIBRATED", "CONTEXT_ONLY", now_utc,
    )


def _wait(
    status: ScenarioStatus,
    regime: str,
    now_utc: datetime,
    evidence: tuple[str, ...],
    limitations: tuple[str, ...],
) -> ScenarioSynthesisReport:
    return ScenarioSynthesisReport(
        status, None, regime, (), (), evidence, (), (), limitations,
        "NOT_AGGREGATED_OR_CALIBRATED", "WAIT", now_utc,
    )
