"""Environment-backed, fail-closed analysis provider assembly for Windows Agent."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

from trader_eye_agent.http_providers import (
    FinnhubEconomicCalendarProvider,
    OllamaEvidenceProvider,
)
from trader_eye_agent.providers import (
    EvidenceProvider,
    MarketEventProvider,
    ProviderEnvelope,
    ProviderGateway,
    ProviderQualification,
    ProviderTransientError,
)
from trader_eye_agent.school_analysis import DeterministicSchoolProvider
from trader_eye_domain.event_risk import ScheduledMarketEvent


class _UnconfiguredEventProvider:
    provider_id = FinnhubEconomicCalendarProvider.provider_id

    def fetch(
        self, *, symbols: tuple[str, ...], timeout_seconds: float,
    ) -> ProviderEnvelope[ScheduledMarketEvent]:
        del symbols, timeout_seconds
        raise ProviderTransientError("economic calendar provider is not configured")


@dataclass(frozen=True, slots=True)
class AnalysisProviderBundle:
    gateway: ProviderGateway
    evidence_providers: tuple[EvidenceProvider, ...]
    event_provider: MarketEventProvider
    qualification_summary: tuple[str, ...]


def _enabled(name: str) -> bool:
    return os.getenv(name, "false").strip().lower() == "true"


def build_analysis_provider_bundle(
    *,
    environment: Mapping[str, str] | None = None,
) -> AnalysisProviderBundle:
    """Build adapters without silently qualifying external vendors.

    Deterministic local analytical rules are enabled by default. Ollama and
    Finnhub require explicit model/token configuration AND an operator-set
    qualification flag after local smoke tests and terms review.
    """
    env = os.environ if environment is None else environment
    evidence: list[EvidenceProvider] = []
    qualifications: list[ProviderQualification] = []
    summary: list[str] = []

    for school in (
        "PRICE_ACTION",
        "TREND_MOMENTUM",
        "VOLATILITY_BREAKOUT",
        "FIBONACCI_RETRACEMENT",
        "SMC_LIQUIDITY_SWEEP",
        "RANGE_MEAN_REVERSION",
    ):
        provider = DeterministicSchoolProvider(school)
        evidence.append(provider)
        qualifications.append(
            ProviderQualification(
                provider.provider_id, True, max_age_seconds=3600,
                timeout_seconds=2.0, max_attempts=1,
            )
        )
        summary.append(f"{provider.provider_id}:qualified-local-rule")

    ollama_model = env.get("TRADER_EYE_OLLAMA_MODEL", "").strip()
    ollama_qualified = env.get("TRADER_EYE_OLLAMA_QUALIFIED", "false").strip().lower() == "true"
    if ollama_model:
        ollama_provider = OllamaEvidenceProvider(
            model=ollama_model,
            school=env.get("TRADER_EYE_OLLAMA_SCHOOL", "AI_TECHNICAL_REVIEW"),
            independence_group=f"ollama-model:{ollama_model}",
            base_url=env.get("TRADER_EYE_OLLAMA_URL", "http://127.0.0.1:11434/"),
        )
        evidence.append(ollama_provider)
        qualifications.append(
            ProviderQualification(
                ollama_provider.provider_id, ollama_qualified, max_age_seconds=180,
                timeout_seconds=8.0, max_attempts=2, retry_backoff_seconds=0.25,
            )
        )
        summary.append(
            f"{ollama_provider.provider_id}:"
            f"{'qualified-by-operator' if ollama_qualified else 'disabled-unqualified'}"
        )
    else:
        summary.append("ollama:not-configured")

    token = env.get("TRADER_EYE_FINNHUB_TOKEN", "").strip()
    if not token:
        try:
            from trader_eye_agent.secret_store import get_secret

            token = get_secret("finnhub-economic-calendar") or ""
        except Exception:
            token = ""
    finnhub_qualified = env.get("TRADER_EYE_FINNHUB_QUALIFIED", "false").strip().lower() == "true"
    if token:
        event_provider: MarketEventProvider = FinnhubEconomicCalendarProvider(token=token)
    else:
        event_provider = _UnconfiguredEventProvider()
    qualifications.append(
        ProviderQualification(
            event_provider.provider_id, bool(token) and finnhub_qualified,
            max_age_seconds=900, timeout_seconds=8.0,
            max_attempts=2, retry_backoff_seconds=0.5,
        )
    )
    summary.append(
        f"{event_provider.provider_id}:"
        f"{'qualified-by-operator' if token and finnhub_qualified else 'disabled-unqualified'}"
    )
    return AnalysisProviderBundle(
        gateway=ProviderGateway(qualifications),
        evidence_providers=tuple(evidence),
        event_provider=event_provider,
        qualification_summary=tuple(summary),
    )
