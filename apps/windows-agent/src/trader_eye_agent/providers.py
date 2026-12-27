"""Provider-neutral, fail-closed adapters for AI evidence and market events.

Provider implementations are injected by the application. This module contains no
vendor SDK, network client, credentials, or paid-provider dependency.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Callable, Generic, Protocol, Sequence, TypeVar

from trader_eye_domain.event_risk import ScheduledMarketEvent
from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.scenario import AgentEvidence


T = TypeVar("T")


class ProviderStatus(StrEnum):
    READY = "READY"
    UNQUALIFIED = "UNQUALIFIED"
    STALE = "STALE"
    INVALID = "INVALID"
    UNAVAILABLE = "UNAVAILABLE"


class ProviderTransientError(RuntimeError):
    """A provider failure that may succeed on a bounded retry."""


@dataclass(frozen=True, slots=True)
class ProviderEnvelope(Generic[T]):
    provider_id: str
    source_id: str
    fetched_at_utc: datetime
    items: tuple[T, ...]


@dataclass(frozen=True, slots=True)
class ProviderQualification:
    """Locally approved provider policy; never populated from provider response."""

    provider_id: str
    qualified: bool
    max_age_seconds: int
    timeout_seconds: float = 8.0
    max_attempts: int = 2
    retry_backoff_seconds: float = 0.25

    def __post_init__(self) -> None:
        if not self.provider_id.strip():
            raise ValueError("provider_id is required")
        if type(self.qualified) is not bool:
            raise ValueError("qualified must be a boolean")
        if type(self.max_age_seconds) is not int or self.max_age_seconds <= 0:
            raise ValueError("max_age_seconds must be a positive integer")
        if not 0 < self.timeout_seconds <= 60:
            raise ValueError("timeout_seconds must be between 0 and 60")
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 4:
            raise ValueError("max_attempts must be between one and four")
        if not 0 <= self.retry_backoff_seconds <= 5:
            raise ValueError("retry_backoff_seconds must be between zero and five")


class EvidenceProvider(Protocol):
    provider_id: str

    def fetch(
        self, *, symbol: str, timeframe: BarTimeframe, bars: Sequence[OHLCBar],
        timeout_seconds: float,
    ) -> ProviderEnvelope[AgentEvidence]: ...


class MarketEventProvider(Protocol):
    provider_id: str

    def fetch(
        self, *, symbols: tuple[str, ...], timeout_seconds: float,
    ) -> ProviderEnvelope[ScheduledMarketEvent]: ...


@dataclass(frozen=True, slots=True)
class ProviderCollection(Generic[T]):
    status: ProviderStatus
    provider_id: str
    source_id: str | None
    fetched_at_utc: datetime | None
    items: tuple[T, ...]
    reason_codes: tuple[str, ...]
    attempts: int


class ProviderGateway:
    """Runs injected adapters under local qualification, freshness and retry policy.

    Adapters MUST enforce the supplied network timeout themselves. The gateway
    also rejects responses that return after the timeout, but Python cannot safely
    terminate an arbitrary synchronous provider call from this thread.
    """

    def __init__(
        self,
        qualifications: Sequence[ProviderQualification],
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        ids = [item.provider_id for item in qualifications]
        if len(ids) != len(set(ids)):
            raise ValueError("provider qualification IDs must be unique")
        self._qualifications = {item.provider_id: item for item in qualifications}
        self._sleep = sleep
        self._monotonic = monotonic

    def collect_evidence(
        self,
        provider: EvidenceProvider,
        *,
        symbol: str,
        timeframe: BarTimeframe,
        bars: Sequence[OHLCBar],
        now_utc: datetime,
    ) -> ProviderCollection[AgentEvidence]:
        return self._collect(
            provider,
            now_utc=now_utc,
            validate=lambda envelope: self._validate_evidence(envelope, symbol),
            invoke=lambda timeout: provider.fetch(
                symbol=symbol, timeframe=timeframe, bars=bars, timeout_seconds=timeout
            ),
        )

    def collect_events(
        self,
        provider: MarketEventProvider,
        *,
        symbols: tuple[str, ...],
        now_utc: datetime,
    ) -> ProviderCollection[ScheduledMarketEvent]:
        normalized = tuple(dict.fromkeys(symbols))
        return self._collect(
            provider,
            now_utc=now_utc,
            validate=lambda envelope: self._validate_events(envelope, normalized),
            invoke=lambda timeout: provider.fetch(
                symbols=normalized, timeout_seconds=timeout
            ),
        )

    def _collect(
        self,
        provider: object,
        *,
        now_utc: datetime,
        validate: Callable[[ProviderEnvelope[T]], str | None],
        invoke: Callable[[float], ProviderEnvelope[T]],
    ) -> ProviderCollection[T]:
        if now_utc.tzinfo is None or now_utc.utcoffset() != timezone.utc.utcoffset(now_utc):
            raise ValueError("now_utc must be normalized to UTC")
        provider_id = getattr(provider, "provider_id", "")
        qualification = self._qualifications.get(provider_id)
        if qualification is None or not qualification.qualified:
            return ProviderCollection(
                ProviderStatus.UNQUALIFIED, str(provider_id), None, None, (),
                ("PROVIDER_NOT_QUALIFIED",), 0,
            )

        for attempt in range(1, qualification.max_attempts + 1):
            started = self._monotonic()
            try:
                envelope = invoke(qualification.timeout_seconds)
                elapsed = self._monotonic() - started
                if elapsed > qualification.timeout_seconds:
                    return self._failure(
                        ProviderStatus.UNAVAILABLE, provider_id, "PROVIDER_TIMEOUT", attempt
                    )
                if not isinstance(envelope, ProviderEnvelope):
                    return self._failure(
                        ProviderStatus.INVALID, provider_id, "PROVIDER_ENVELOPE_INVALID", attempt
                    )
                if envelope.provider_id != provider_id or not envelope.source_id.strip():
                    return self._failure(
                        ProviderStatus.INVALID, provider_id, "PROVIDER_IDENTITY_MISMATCH", attempt
                    )
                fetched_at = envelope.fetched_at_utc
                if fetched_at.tzinfo is None or (
                    fetched_at.utcoffset() != timezone.utc.utcoffset(fetched_at)
                ):
                    return self._failure(
                        ProviderStatus.INVALID, provider_id, "PROVIDER_TIMESTAMP_INVALID", attempt
                    )
                future_offset = (fetched_at - now_utc).total_seconds()
                if future_offset > elapsed + 0.25:
                    return self._failure(
                        ProviderStatus.INVALID, provider_id, "PROVIDER_TIMESTAMP_IN_FUTURE", attempt
                    )
                age = max(0.0, -future_offset)
                if age > qualification.max_age_seconds:
                    return ProviderCollection(
                        ProviderStatus.STALE, provider_id, envelope.source_id, fetched_at, (),
                        ("PROVIDER_RESPONSE_STALE",), attempt,
                    )
                invalid_reason = validate(envelope)
                if invalid_reason is not None:
                    return ProviderCollection(
                        ProviderStatus.INVALID, provider_id, envelope.source_id, fetched_at, (),
                        (invalid_reason,), attempt,
                    )
                return ProviderCollection(
                    ProviderStatus.READY, provider_id, envelope.source_id, fetched_at,
                    tuple(envelope.items), (), attempt,
                )
            except (TimeoutError, ProviderTransientError):
                if attempt == qualification.max_attempts:
                    return self._failure(
                        ProviderStatus.UNAVAILABLE, provider_id, "PROVIDER_RETRIES_EXHAUSTED", attempt
                    )
                delay = qualification.retry_backoff_seconds * (2 ** (attempt - 1))
                if delay:
                    self._sleep(delay)
            except Exception as exc:
                return self._failure(
                    ProviderStatus.UNAVAILABLE,
                    provider_id,
                    f"PROVIDER_ERROR_{type(exc).__name__}",
                    attempt,
                )
        return self._failure(
            ProviderStatus.UNAVAILABLE, provider_id, "PROVIDER_RETRIES_EXHAUSTED",
            qualification.max_attempts,
        )

    @staticmethod
    def _validate_evidence(
        envelope: ProviderEnvelope[AgentEvidence], symbol: str,
    ) -> str | None:
        seen_agents: set[str] = set()
        for item in envelope.items:
            if item.agent_id in seen_agents:
                return "DUPLICATE_AGENT_EVIDENCE"
            seen_agents.add(item.agent_id)
            if item.outcome.value == "READY" and envelope.source_id not in item.source_ids:
                return "EVIDENCE_SOURCE_ID_NOT_BOUND_TO_PROVIDER"
            if item.as_of_utc > envelope.fetched_at_utc:
                return "EVIDENCE_TIMESTAMP_AFTER_PROVIDER_FETCH"
        return None

    @staticmethod
    def _validate_events(
        envelope: ProviderEnvelope[ScheduledMarketEvent], symbols: tuple[str, ...],
    ) -> str | None:
        event_ids: set[str] = set()
        for item in envelope.items:
            if item.event_id in event_ids:
                return "DUPLICATE_EVENT_ID"
            event_ids.add(item.event_id)
            if item.source != envelope.provider_id:
                return "EVENT_SOURCE_PROVIDER_MISMATCH"
            if not set(item.affected_symbols).issubset(set(symbols)):
                return "EVENT_CONTAINS_UNREQUESTED_SYMBOL"
            if item.scheduled_at_utc.tzinfo is None or (
                item.scheduled_at_utc.utcoffset()
                != timezone.utc.utcoffset(item.scheduled_at_utc)
            ):
                return "EVENT_TIMESTAMP_INVALID"
        return None

    @staticmethod
    def _failure(
        status: ProviderStatus, provider_id: str, reason: str, attempts: int,
    ) -> ProviderCollection[T]:
        return ProviderCollection(status, provider_id, None, None, (), (reason,), attempts)
