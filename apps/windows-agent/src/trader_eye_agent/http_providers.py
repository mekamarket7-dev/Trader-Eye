"""HTTP-backed optional AI and economic-calendar provider adapters.

The Ollama adapter targets a locally hosted model. The Finnhub adapter requires
an operator-supplied token and a separate review of current licensing/usage terms.
Neither adapter can execute trades or override risk controls.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

from trader_eye_agent.providers import ProviderEnvelope, ProviderTransientError
from trader_eye_domain.event_risk import ScheduledMarketEvent
from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.scenario import AgentEvidence, AgentOutcome, EvidenceQuality


_COUNTRY_CURRENCY = {
    "AU": "AUD", "AUSTRALIA": "AUD",
    "CA": "CAD", "CANADA": "CAD",
    "CH": "CHF", "SWITZERLAND": "CHF",
    "EU": "EUR", "EURO AREA": "EUR", "GERMANY": "EUR", "FRANCE": "EUR",
    "IT": "EUR", "SPAIN": "EUR",
    "GB": "GBP", "UK": "GBP", "UNITED KINGDOM": "GBP",
    "JP": "JPY", "JAPAN": "JPY",
    "NZ": "NZD", "NEW ZEALAND": "NZD",
    "US": "USD", "USA": "USD", "UNITED STATES": "USD",
}


def _http_json(request: Request, timeout_seconds: float) -> tuple[dict[str, Any], bytes]:
    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            raw = response.read()
    except HTTPError as exc:
        if exc.code == 429 or exc.code >= 500:
            raise ProviderTransientError(f"HTTP provider returned {exc.code}") from exc
        raise ValueError(f"HTTP provider rejected request with {exc.code}") from exc
    except (TimeoutError, URLError) as exc:
        raise ProviderTransientError("HTTP provider connection failed") from exc
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("HTTP provider returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("HTTP provider JSON root must be an object")
    return payload, raw


class OllamaEvidenceProvider:
    """Local Ollama chat adapter that emits one strictly validated AgentEvidence."""

    def __init__(
        self,
        *,
        model: str,
        school: str,
        independence_group: str,
        base_url: str = "http://127.0.0.1:11434/",
        provider_id: str | None = None,
        model_version: str | None = None,
        valid_for_seconds: int = 120,
    ) -> None:
        if not model.strip() or not school.strip() or not independence_group.strip():
            raise ValueError("Ollama model, school and independence group are required")
        if not 1 <= valid_for_seconds <= 3600:
            raise ValueError("valid_for_seconds must be between 1 and 3600")
        parsed_url = urlsplit(base_url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.hostname:
            raise ValueError("Ollama endpoint must be an HTTP(S) URL")
        if parsed_url.scheme == "http" and parsed_url.hostname not in {
            "127.0.0.1", "localhost"
        }:
            raise ValueError("remote Ollama endpoints must use HTTPS")
        self.model = model
        self.school = school.strip().upper()
        self.independence_group = independence_group
        self.base_url = base_url.rstrip("/") + "/"
        self.provider_id = provider_id or f"ollama:{model}:{self.school.lower()}"
        self.model_version = model_version or f"ollama:{model}"
        self.valid_for_seconds = valid_for_seconds

    def fetch(
        self, *, symbol: str, timeframe: BarTimeframe,
        bars: tuple[OHLCBar, ...] | list[OHLCBar], timeout_seconds: float,
    ) -> ProviderEnvelope[AgentEvidence]:
        now = datetime.now(timezone.utc)
        ordered = tuple(bars[-80:])
        if len(ordered) < 35:
            raise ValueError("Ollama analysis requires at least 35 closed OHLC bars")
        if any(
            item.symbol != symbol or item.timeframe is not timeframe
            or not item.is_closed_at_capture or item.close_time_utc > now
            for item in ordered
        ):
            raise ValueError("Ollama input must be matching, closed, non-future broker bars")
        bar_payload = [
            {
                "open_time_utc": item.open_time_utc.isoformat(),
                "open": str(item.open), "high": str(item.high),
                "low": str(item.low), "close": str(item.close),
                "tick_volume": item.tick_volume,
                "spread_points": item.spread_points,
            }
            for item in ordered
        ]
        prompt = {
            "symbol": symbol,
            "timeframe": timeframe.value,
            "bar_count": len(bar_payload),
            "bars": bar_payload,
            "required_output": {
                "direction": "BULLISH | BEARISH | NEUTRAL",
                "evidence": ["specific claims tied to supplied bars only"],
                "counter_evidence": ["specific contradictory facts or empty array"],
                "invalidation_price": "decimal string or null",
            },
        }
        body = json.dumps(
            {
                "model": self.model,
                "stream": False,
                "format": "json",
                "options": {"temperature": 0},
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a read-only technical-analysis research assistant. "
                            "Analyze only the supplied completed OHLC bars. Do not invent "
                            "news, order flow, centralized volume, broker facts, probabilities, "
                            "or future prices. Tick volume is not centralized volume. "
                            "If evidence is insufficient or contradictory, return NEUTRAL. "
                            "For BULLISH, invalidation_price must be below the latest close; "
                            "for BEARISH it must be above. Return only the requested JSON."
                        ),
                    },
                    {"role": "user", "content": json.dumps(prompt, separators=(",", ":"))},
                ],
            },
            separators=(",", ":"),
        ).encode()
        request = Request(
            urljoin(self.base_url, "api/chat"),
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        response, raw = _http_json(request, timeout_seconds)
        message = response.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise ValueError("Ollama response is missing message.content")
        try:
            output = json.loads(message["content"])
        except json.JSONDecodeError as exc:
            raise ValueError("Ollama model response is not valid JSON") from exc
        if not isinstance(output, dict) or set(output) != {
            "direction", "evidence", "counter_evidence", "invalidation_price"
        }:
            raise ValueError("Ollama output fields do not match the evidence contract")
        direction = str(output["direction"]).upper()
        evidence = output["evidence"]
        counter = output["counter_evidence"]
        if (
            direction not in {"BULLISH", "BEARISH", "NEUTRAL"}
            or not isinstance(evidence, list) or not isinstance(counter, list)
            or any(not isinstance(item, str) or not item.strip() for item in evidence + counter)
            or len(evidence) > 8 or len(counter) > 8
        ):
            raise ValueError("Ollama evidence content is invalid")
        source_id = "ollama:" + hashlib.sha256(raw).hexdigest()
        invalidation: Decimal | None = None
        if output["invalidation_price"] is not None:
            try:
                invalidation = Decimal(str(output["invalidation_price"]))
            except InvalidOperation as exc:
                raise ValueError("Ollama invalidation price is not decimal") from exc
            if not invalidation.is_finite() or invalidation <= 0:
                raise ValueError("Ollama invalidation price must be finite and positive")
        latest_close = ordered[-1].close
        if (
            direction == "BULLISH" and (invalidation is None or invalidation >= latest_close)
        ) or (
            direction == "BEARISH" and (invalidation is None or invalidation <= latest_close)
        ):
            direction = "NEUTRAL"
            invalidation = None
            evidence = evidence + [
                "ABSTAINED: model invalidation was absent or directionally invalid"
            ]
        if direction == "NEUTRAL":
            invalidation = None
        outcome = AgentOutcome.READY if direction != "NEUTRAL" else AgentOutcome.ABSTAIN
        item = AgentEvidence(
            agent_id=f"ollama-{self.school.lower()}",
            school=self.school,
            outcome=outcome,
            direction=direction if outcome is AgentOutcome.READY else "NONE",
            independence_group=self.independence_group,
            regime="UNCLASSIFIED",
            regime_fit=False,
            source_quality=EvidenceQuality.MEDIUM,
            as_of_utc=ordered[-1].close_time_utc,
            valid_for_seconds=max(self.valid_for_seconds, timeframe.seconds * 2),
            model_version=self.model_version,
            evidence=tuple(item[:300] for item in evidence),
            counter_evidence=tuple(item[:300] for item in counter),
            invalidation_price=invalidation,
            source_ids=(source_id,),
            limitations=(
                "LLM_OUTPUT_IS_ADVISORY_AND_NOT_INDEPENDENTLY_VERIFIED",
                "SHARED_BROKER_OHLC_INPUT; NOT_AN_INDEPENDENT_MARKET_DATA_FEED",
                "NO_CALIBRATED_CONFIDENCE_OR_PROFITABILITY_CLAIM",
            ),
        )
        return ProviderEnvelope(self.provider_id, source_id, now, (item,))


class FinnhubEconomicCalendarProvider:
    """Finnhub economic-calendar adapter; requires a separately approved API token."""

    provider_id = "finnhub-economic-calendar"

    def __init__(
        self, *, token: str, base_url: str = "https://finnhub.io/api/v1/",
        horizon_days: int = 7,
    ) -> None:
        if not token.strip():
            raise ValueError("Finnhub token is required")
        if not 1 <= horizon_days <= 14:
            raise ValueError("horizon_days must be between 1 and 14")
        if not base_url.startswith("https://"):
            raise ValueError("Finnhub endpoint must use HTTPS")
        self._token = token
        self._base_url = base_url.rstrip("/") + "/"
        self._horizon_days = horizon_days

    def fetch(
        self, *, symbols: tuple[str, ...], timeout_seconds: float,
    ) -> ProviderEnvelope[ScheduledMarketEvent]:
        fetched_at = datetime.now(timezone.utc)
        start = (fetched_at - timedelta(days=1)).date().isoformat()
        end = (fetched_at + timedelta(days=self._horizon_days)).date().isoformat()
        query = urlencode({"from": start, "to": end, "token": self._token})
        request = Request(
            urljoin(self._base_url, "calendar/economic") + "?" + query,
            headers={"Accept": "application/json", "User-Agent": "TraderEye-ReadOnly/1"},
        )
        payload, raw = _http_json(request, timeout_seconds)
        rows = payload.get("economicCalendar")
        if not isinstance(rows, list):
            raise ValueError("Finnhub response is missing economicCalendar array")
        normalized_symbols = tuple(dict.fromkeys(item.upper() for item in symbols))
        events: list[ScheduledMarketEvent] = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Finnhub calendar contains a non-object event")
            name = row.get("event")
            country = str(row.get("country", "")).strip().upper()
            raw_time = row.get("time")
            if not isinstance(name, str) or not name.strip() or not isinstance(raw_time, str):
                raise ValueError("Finnhub event is missing its name or scheduled time")
            try:
                scheduled = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
            except ValueError:
                try:
                    scheduled = datetime.strptime(raw_time, "%Y-%m-%d %H:%M:%S")
                except ValueError as exc:
                    raise ValueError("Finnhub event time is not parseable") from exc
            if scheduled.tzinfo is None:
                # Finnhub documents calendar event times in UTC.
                scheduled = scheduled.replace(tzinfo=timezone.utc)
            scheduled = scheduled.astimezone(timezone.utc)
            currency = _COUNTRY_CURRENCY.get(country)
            affected = (
                tuple(item for item in normalized_symbols if currency and currency in item)
                if currency else normalized_symbols
            )
            raw_impact = str(row.get("impact", "")).strip().upper()
            impact = raw_impact if raw_impact in {"HIGH", "MEDIUM", "LOW"} else "HIGH"
            event_key = "|".join((country, name.strip(), scheduled.isoformat()))
            event_id = hashlib.sha256(event_key.encode()).hexdigest()
            events.append(
                ScheduledMarketEvent(
                    event_id=event_id,
                    source=self.provider_id,
                    affected_symbols=affected,
                    impact=impact,
                    scheduled_at_utc=scheduled,
                    state="CONFIRMED",
                )
            )
        source_id = "finnhub:" + hashlib.sha256(raw).hexdigest()
        return ProviderEnvelope(
            self.provider_id, source_id, fetched_at, tuple(events)
        )
