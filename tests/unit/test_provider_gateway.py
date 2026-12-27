from datetime import datetime, timedelta, timezone

import pytest

from trader_eye_agent.providers import (
    ProviderEnvelope,
    ProviderGateway,
    ProviderQualification,
    ProviderStatus,
    ProviderTransientError,
)
from trader_eye_domain.event_risk import ScheduledMarketEvent
from trader_eye_domain.market_data import BarTimeframe
from trader_eye_domain.scenario import AgentEvidence, AgentOutcome, EvidenceQuality


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


def evidence(agent_id="agent-1", source_id="source-1"):
    return AgentEvidence(
        agent_id=agent_id,
        school="PRICE_ACTION",
        outcome=AgentOutcome.READY,
        direction="NEUTRAL",
        independence_group=agent_id,
        regime="TRENDING",
        regime_fit=True,
        source_quality=EvidenceQuality.HIGH,
        as_of_utc=NOW,
        valid_for_seconds=60,
        model_version="fixture-v1",
        evidence=("closed-bar structure",),
        counter_evidence=(),
        invalidation_price=None,
        source_ids=(source_id,),
    )


class FakeEvidenceProvider:
    provider_id = "free-local-model"

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.timeouts = []

    def fetch(self, *, symbol, timeframe, bars, timeout_seconds):
        self.calls += 1
        self.timeouts.append(timeout_seconds)
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class FakeEventProvider:
    provider_id = "free-calendar"

    def __init__(self, response):
        self.response = response
        self.calls = 0

    def fetch(self, *, symbols, timeout_seconds):
        self.calls += 1
        return self.response


def gateway(*, qualified=True, max_age=60, attempts=2, sleep=None, monotonic=None):
    kwargs = {}
    if sleep is not None:
        kwargs["sleep"] = sleep
    if monotonic is not None:
        kwargs["monotonic"] = monotonic
    return ProviderGateway(
        (
            ProviderQualification(
                "free-local-model",
                qualified,
                max_age,
                timeout_seconds=1.0,
                max_attempts=attempts,
                retry_backoff_seconds=0.1,
            ),
            ProviderQualification(
                "free-calendar",
                qualified,
                max_age,
                timeout_seconds=1.0,
                max_attempts=attempts,
                retry_backoff_seconds=0.1,
            ),
        ),
        **kwargs,
    )


def collect(provider, configured_gateway=None):
    return (configured_gateway or gateway()).collect_evidence(
        provider, symbol="EURUSD", timeframe=BarTimeframe.M5, bars=(), now_utc=NOW
    )


def test_unqualified_provider_is_not_called():
    provider = FakeEvidenceProvider([])
    result = collect(provider, gateway(qualified=False))
    assert result.status is ProviderStatus.UNQUALIFIED
    assert result.reason_codes == ("PROVIDER_NOT_QUALIFIED",)
    assert result.attempts == 0
    assert provider.calls == 0


def test_transient_failure_retries_with_bounded_exponential_backoff():
    sleeps = []
    envelope = ProviderEnvelope("free-local-model", "source-1", NOW, (evidence(),))
    provider = FakeEvidenceProvider([ProviderTransientError("temporary"), envelope])
    result = collect(provider, gateway(sleep=sleeps.append))
    assert result.status is ProviderStatus.READY
    assert result.attempts == 2
    assert provider.calls == 2
    assert sleeps == [0.1]


def test_fetch_timestamp_within_actual_provider_call_duration_is_accepted():
    ticks = iter((0.0, 0.5))
    envelope = ProviderEnvelope(
        "free-local-model", "source-1", NOW + timedelta(seconds=0.4), (evidence(),)
    )
    provider = FakeEvidenceProvider([envelope])
    result = collect(provider, gateway(monotonic=lambda: next(ticks)))
    assert result.status is ProviderStatus.READY
    assert result.attempts == 1


def test_stale_response_is_rejected_without_retry():
    envelope = ProviderEnvelope("free-local-model", "source-1", NOW - timedelta(seconds=61), ())
    provider = FakeEvidenceProvider([envelope])
    result = collect(provider, gateway(max_age=60))
    assert result.status is ProviderStatus.STALE
    assert result.items == ()
    assert provider.calls == 1


def test_future_fetch_timestamp_and_provider_identity_are_rejected():
    cases = (
        (
            ProviderEnvelope("free-local-model", "source-1", NOW + timedelta(seconds=1), ()),
            "PROVIDER_TIMESTAMP_IN_FUTURE",
        ),
        (ProviderEnvelope("other-provider", "source-1", NOW, ()), "PROVIDER_IDENTITY_MISMATCH"),
    )
    for envelope, expected in cases:
        result = collect(FakeEvidenceProvider([envelope]))
        assert result.status is ProviderStatus.INVALID
        assert result.reason_codes == (expected,)


def test_duplicate_agent_and_unbound_source_evidence_are_rejected():
    duplicate = evidence()
    result = collect(
        FakeEvidenceProvider(
            [ProviderEnvelope("free-local-model", "source-1", NOW, (duplicate, duplicate))]
        )
    )
    assert result.reason_codes == ("DUPLICATE_AGENT_EVIDENCE",)

    result = collect(
        FakeEvidenceProvider(
            [ProviderEnvelope("free-local-model", "source-1", NOW, (evidence(source_id="other"),))]
        )
    )
    assert result.reason_codes == ("EVIDENCE_SOURCE_ID_NOT_BOUND_TO_PROVIDER",)


def test_retry_exhaustion_returns_unavailable_and_empty_evidence():
    provider = FakeEvidenceProvider([TimeoutError("timeout"), ProviderTransientError("still down")])
    result = collect(provider, gateway(attempts=2))
    assert result.status is ProviderStatus.UNAVAILABLE
    assert result.reason_codes == ("PROVIDER_RETRIES_EXHAUSTED",)
    assert result.items == ()
    assert result.attempts == 2


def test_late_provider_response_is_rejected_as_timeout():
    ticks = iter((0.0, 1.5))
    envelope = ProviderEnvelope("free-local-model", "source-1", NOW, ())
    result = collect(FakeEvidenceProvider([envelope]), gateway(monotonic=lambda: next(ticks)))
    assert result.status is ProviderStatus.UNAVAILABLE
    assert result.reason_codes == ("PROVIDER_TIMEOUT",)


def test_event_provider_rejects_duplicate_ids_and_unrequested_symbols():
    duplicate = ScheduledMarketEvent("event-1", "free-calendar", ("EURUSD",), "HIGH", NOW)
    provider = FakeEventProvider(
        ProviderEnvelope("free-calendar", "calendar-feed", NOW, (duplicate, duplicate))
    )
    result = gateway().collect_events(provider, symbols=("EURUSD",), now_utc=NOW)
    assert result.status is ProviderStatus.INVALID
    assert result.reason_codes == ("DUPLICATE_EVENT_ID",)

    unrelated = ScheduledMarketEvent("event-2", "free-calendar", ("USDJPY",), "HIGH", NOW)
    provider = FakeEventProvider(
        ProviderEnvelope("free-calendar", "calendar-feed", NOW, (unrelated,))
    )
    result = gateway().collect_events(provider, symbols=("EURUSD",), now_utc=NOW)
    assert result.reason_codes == ("EVENT_CONTAINS_UNREQUESTED_SYMBOL",)


def test_event_provider_source_must_match_qualified_provider():
    event = ScheduledMarketEvent("event-1", "untrusted-source", ("EURUSD",), "HIGH", NOW)
    provider = FakeEventProvider(ProviderEnvelope("free-calendar", "calendar-feed", NOW, (event,)))
    result = gateway().collect_events(provider, symbols=("EURUSD",), now_utc=NOW)
    assert result.reason_codes == ("EVENT_SOURCE_PROVIDER_MISMATCH",)


def test_naive_now_is_rejected():
    provider = FakeEvidenceProvider([])
    with pytest.raises(ValueError, match="normalized to UTC"):
        gateway().collect_evidence(
            provider,
            symbol="EURUSD",
            timeframe=BarTimeframe.M5,
            bars=(),
            now_utc=datetime(2026, 12, 26, 12, 0),
        )
