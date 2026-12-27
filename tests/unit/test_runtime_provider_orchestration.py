from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from trader_eye_agent.providers import ProviderEnvelope, ProviderGateway, ProviderQualification
from trader_eye_agent import runtime as runtime_module
from trader_eye_agent.runtime import ReadOnlyAgentRuntime
from trader_eye_domain.market_data import BarTimeframe
from trader_eye_domain.scenario import AgentEvidence, AgentOutcome, EvidenceQuality


NOW = datetime.now(timezone.utc)


class ReadyEvidenceProvider:
    provider_id = "local-ai"

    def fetch(self, *, symbol, timeframe, bars, timeout_seconds):
        evidence = AgentEvidence(
            agent_id="price-action-agent",
            school="PRICE_ACTION",
            outcome=AgentOutcome.READY,
            direction="NEUTRAL",
            independence_group="local-price-action",
            regime="TRENDING",
            regime_fit=True,
            source_quality=EvidenceQuality.HIGH,
            as_of_utc=NOW,
            valid_for_seconds=60,
            model_version="local-model-v1",
            evidence=("closed-bar structure",),
            counter_evidence=(),
            invalidation_price=None,
            source_ids=("local-ai-response-1",),
        )
        return ProviderEnvelope(self.provider_id, "local-ai-response-1", NOW, (evidence,))


class StaleEventProvider:
    provider_id = "calendar"

    def fetch(self, *, symbols, timeout_seconds):
        return ProviderEnvelope(
            self.provider_id, "calendar-response-1", NOW - timedelta(hours=1), ()
        )


def test_runtime_provider_path_preserves_ai_evidence_and_blocks_stale_events(monkeypatch):
    gateway = ProviderGateway(
        (ProviderQualification("local-ai", True, 60), ProviderQualification("calendar", True, 60)),
        sleep=lambda _: None,
    )
    runtime = object.__new__(ReadOnlyAgentRuntime)
    runtime._regime_thresholds = {"EURUSD|M5": object()}
    runtime._bar_timeframes = (BarTimeframe.M5, BarTimeframe.M15)
    monkeypatch.setattr(
        runtime_module,
        "classify_market_regime",
        lambda *_args: SimpleNamespace(regime=SimpleNamespace(value="TRENDING")),
    )
    captured = {}

    def fake_evaluate(request, **kwargs):
        captured.update(kwargs)
        return "decision-result"

    monkeypatch.setattr(runtime, "evaluate_analyzed_candidate", fake_evaluate)
    request = SimpleNamespace(
        proposal=SimpleNamespace(symbol="EURUSD"),
        bars=(SimpleNamespace(timeframe=BarTimeframe.M5),),
    )

    result = runtime.evaluate_with_providers(
        request,
        provider_gateway=gateway,
        evidence_providers=(ReadyEvidenceProvider(),),
        event_provider=StaleEventProvider(),
        timeframe_evidence=(),
        timeframe_bars={},
    )

    assert result == "decision-result"
    assert len(captured["agent_evidence"]) == 1
    assert captured["agent_evidence"][0].agent_id == "price-action-agent"
    assert captured["scheduled_events"] == ()
    assert captured["event_feed_source_qualified"] is False
    assert captured["event_feed_source"] is None
    assert any(
        reason.startswith("EVENT_PROVIDER:calendar:PROVIDER_RESPONSE_STALE")
        for reason in captured["provider_failure_reasons"]
    )



class ReadyOllamaProvider:
    provider_id = "ollama:fixture"

    def fetch(self, *, symbol, timeframe, bars, timeout_seconds):
        del symbol, timeframe, bars, timeout_seconds
        item = AgentEvidence(
            agent_id="ollama-price-action",
            school="PRICE_ACTION",
            outcome=AgentOutcome.READY,
            direction="BULLISH",
            independence_group="ollama:fixture",
            regime="TRENDING",
            regime_fit=True,
            source_quality=EvidenceQuality.MEDIUM,
            as_of_utc=NOW,
            valid_for_seconds=60,
            model_version="ollama-fixture-v1",
            evidence=("model narrative claim",),
            counter_evidence=(),
            invalidation_price=Decimal("1.09000"),
            source_ids=("ollama-response-1",),
        )
        return ProviderEnvelope(
            self.provider_id, "ollama-response-1", NOW, (item,)
        )


def test_llm_evidence_is_audited_but_never_counts_as_independent_school(monkeypatch):
    gateway = ProviderGateway(
        (
            ProviderQualification("local-ai", True, 60),
            ProviderQualification("ollama:fixture", True, 60),
            ProviderQualification("calendar", True, 60),
        ),
        sleep=lambda _: None,
    )
    runtime = object.__new__(ReadOnlyAgentRuntime)
    runtime._regime_thresholds = {"EURUSD|M5": object()}
    runtime._bar_timeframes = (BarTimeframe.M5, BarTimeframe.M15)
    monkeypatch.setattr(
        runtime_module,
        "classify_market_regime",
        lambda *_args: SimpleNamespace(regime=SimpleNamespace(value="TRENDING")),
    )
    captured = {}

    def fake_evaluate(request, **kwargs):
        captured.update(kwargs)
        return "decision-result"

    monkeypatch.setattr(runtime, "evaluate_analyzed_candidate", fake_evaluate)
    request = SimpleNamespace(
        proposal=SimpleNamespace(symbol="EURUSD"),
        bars=(SimpleNamespace(timeframe=BarTimeframe.M5),),
    )
    runtime.evaluate_with_providers(
        request,
        provider_gateway=gateway,
        evidence_providers=(ReadyEvidenceProvider(), ReadyOllamaProvider()),
        event_provider=StaleEventProvider(),
        timeframe_evidence=(),
        timeframe_bars={},
    )
    evidence = {item.agent_id: item for item in captured["agent_evidence"]}
    assert evidence["price-action-agent"].regime_fit is True
    assert evidence["ollama-price-action"].regime_fit is False
    assert any(
        reason.startswith("EVENT_PROVIDER:calendar:")
        for reason in captured["provider_failure_reasons"]
    )
