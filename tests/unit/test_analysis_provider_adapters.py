import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_agent import http_providers
from trader_eye_agent.analysis_provider_bundle import build_analysis_provider_bundle
from trader_eye_agent.http_providers import FinnhubEconomicCalendarProvider, OllamaEvidenceProvider
from trader_eye_agent.providers import ProviderStatus
from trader_eye_agent.school_analysis import (
    DeterministicSchoolProvider,
    build_timeframe_evidence,
    school_regime_fit,
)
from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.scenario import AgentOutcome


NOW = datetime.now(timezone.utc)


def make_bars(timeframe: BarTimeframe, count: int = 60):
    bars = []
    for index in range(count):
        opened = NOW - timeframe.duration * (count - index)
        price = Decimal("1.10000") + Decimal(index) * Decimal("0.00050")
        bars.append(
            OHLCBar(
                symbol="EURUSD",
                timeframe=timeframe,
                open_time_utc=opened,
                open=price,
                high=price + Decimal("0.00020"),
                low=price - Decimal("0.00010"),
                close=price + Decimal("0.00015"),
                tick_volume=100 + index,
                spread_points=8,
                real_volume=0,
                captured_at_utc=NOW,
                source="MT5",
            )
        )
    return tuple(bars)


def make_flat_bars_with_final_drop():
    bars = []
    for index in range(60):
        opened = NOW - BarTimeframe.M5.duration * (60 - index)
        price = Decimal("1.10000") if index < 59 else Decimal("1.08000")
        bars.append(
            OHLCBar(
                symbol="EURUSD",
                timeframe=BarTimeframe.M5,
                open_time_utc=opened,
                open=price,
                high=price + Decimal("0.00020"),
                low=price - Decimal("0.00020"),
                close=price,
                tick_volume=100,
                spread_points=8,
                real_volume=0,
                captured_at_utc=NOW,
                source="MT5",
            )
        )
    return tuple(bars)


def make_sweep_bars():
    bars = []
    for index in range(60):
        opened = NOW - BarTimeframe.M5.duration * (60 - index)
        price = Decimal("1.10000") + Decimal(index) * Decimal("0.00010")
        high = price + Decimal("0.00020")
        close = price + Decimal("0.00010")
        if index == 54:
            high = price + Decimal("0.00300")
            close = price + Decimal("0.00100")
        if index == 59:
            high = Decimal("1.10860")
            close = Decimal("1.10600")
        bars.append(
            OHLCBar(
                symbol="EURUSD",
                timeframe=BarTimeframe.M5,
                open_time_utc=opened,
                open=price,
                high=high,
                low=price - Decimal("0.00010"),
                close=close,
                tick_volume=100,
                spread_points=8,
                real_volume=0,
                captured_at_utc=NOW,
                source="MT5",
            )
        )
    return tuple(bars)


class FakeResponse:
    def __init__(self, payload: bytes):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.payload


def test_deterministic_trend_momentum_school_emits_bounded_evidence():
    bars = make_bars(BarTimeframe.M5)
    provider = DeterministicSchoolProvider("TREND_MOMENTUM")
    envelope = provider.fetch(
        symbol="EURUSD", timeframe=BarTimeframe.M5, bars=bars, timeout_seconds=1
    )
    evidence = envelope.items[0]
    assert envelope.provider_id == provider.provider_id
    assert envelope.source_id in evidence.source_ids
    assert evidence.outcome is AgentOutcome.READY
    assert evidence.direction == "BULLISH"
    assert evidence.invalidation_price < bars[-1].close
    assert evidence.confidence is None
    assert "TICK_VOLUME_IS_NOT_CENTRALIZED_VOLUME_OR_ORDER_FLOW_DELTA" in evidence.limitations


def test_mtf_evidence_is_derived_from_distinct_closed_broker_series():
    m5 = make_bars(BarTimeframe.M5)
    m15 = make_bars(BarTimeframe.M15)
    result = build_timeframe_evidence(
        {BarTimeframe.M5: m5, BarTimeframe.M15: m15},
        symbol="EURUSD",
        now_utc=NOW,
    )
    assert tuple(item.timeframe for item in result) == (
        BarTimeframe.M5,
        BarTimeframe.M15,
    )
    assert all(item.status == "READY" for item in result)
    assert all(item.direction == "BULLISH" for item in result)
    assert all(item.evidence_ids for item in result)


def test_mtf_rejects_forming_bars():
    bars = list(make_bars(BarTimeframe.M5))
    bars[-1] = OHLCBar(
        symbol="EURUSD",
        timeframe=BarTimeframe.M5,
        open_time_utc=NOW - timedelta(minutes=2),
        open=Decimal("1.13000"),
        high=Decimal("1.13020"),
        low=Decimal("1.12990"),
        close=Decimal("1.13015"),
        tick_volume=10,
        spread_points=8,
        real_volume=0,
        captured_at_utc=NOW,
        source="MT5",
    )
    try:
        build_timeframe_evidence({BarTimeframe.M5: tuple(bars)}, symbol="EURUSD", now_utc=NOW)
    except ValueError as exc:
        assert "forming or future" in str(exc)
    else:
        raise AssertionError("forming bar was accepted")


def test_ollama_adapter_parses_json_and_rejects_invalid_directional_invalidation(monkeypatch):
    bars = make_bars(BarTimeframe.M5)
    provider = OllamaEvidenceProvider(
        model="qwen2.5:7b",
        school="AI_TECHNICAL_REVIEW",
        independence_group="ollama:qwen2.5:7b",
    )
    output = {
        "direction": "BULLISH",
        "evidence": ["close above EMA on supplied bars"],
        "counter_evidence": ["no independent order-flow evidence"],
        "invalidation_price": str(bars[-1].close - Decimal("0.00200")),
    }
    raw = json.dumps(
        {"message": {"content": json.dumps(output)}, "done": True}
    ).encode()
    monkeypatch.setattr(http_providers, "urlopen", lambda *_args, **_kwargs: FakeResponse(raw))
    envelope = provider.fetch(
        symbol="EURUSD", timeframe=BarTimeframe.M5, bars=bars, timeout_seconds=2
    )
    evidence = envelope.items[0]
    assert evidence.outcome is AgentOutcome.READY
    assert evidence.direction == "BULLISH"
    assert evidence.model_version == "ollama:qwen2.5:7b"
    assert evidence.confidence is None
    assert envelope.source_id in evidence.source_ids

    invalid_output = dict(output, invalidation_price=str(bars[-1].close + Decimal("0.001")))
    invalid_raw = json.dumps(
        {"message": {"content": json.dumps(invalid_output)}, "done": True}
    ).encode()
    monkeypatch.setattr(
        http_providers, "urlopen", lambda *_args, **_kwargs: FakeResponse(invalid_raw)
    )
    abstained = provider.fetch(
        symbol="EURUSD", timeframe=BarTimeframe.M5, bars=bars, timeout_seconds=2
    ).items[0]
    assert abstained.outcome is AgentOutcome.ABSTAIN
    assert abstained.direction == "NONE"
    assert abstained.invalidation_price is None


def test_finnhub_adapter_maps_country_currency_and_timestamps(monkeypatch):
    payload = {
        "economicCalendar": [
            {
                "event": "Consumer Price Index",
                "country": "US",
                "time": "2026-12-28 13:30:00",
                "impact": "high",
            }
        ]
    }
    raw = json.dumps(payload).encode()
    monkeypatch.setattr(http_providers, "urlopen", lambda *_args, **_kwargs: FakeResponse(raw))
    provider = FinnhubEconomicCalendarProvider(token="test-token")
    envelope = provider.fetch(
        symbols=("EURGBP", "USDJPY"), timeout_seconds=2
    )
    assert envelope.provider_id == "finnhub-economic-calendar"
    assert len(envelope.items) == 1
    event = envelope.items[0]
    assert event.source == envelope.provider_id
    assert event.impact == "HIGH"
    assert event.affected_symbols == ("USDJPY",)
    assert event.scheduled_at_utc.tzinfo == timezone.utc


def test_provider_bundle_never_auto_qualifies_external_services():
    bundle = build_analysis_provider_bundle(
        environment={
            "TRADER_EYE_OLLAMA_MODEL": "qwen2.5:7b",
            "TRADER_EYE_FINNHUB_TOKEN": "fixture-token",
        }
    )
    assert len(bundle.evidence_providers) == 7
    assert any("ollama:" in item and "disabled-unqualified" in item for item in bundle.qualification_summary)
    assert any("finnhub-economic-calendar:disabled-unqualified" == item for item in bundle.qualification_summary)
    result = bundle.gateway.collect_events(
        bundle.event_provider, symbols=("EURUSD",), now_utc=NOW
    )
    assert result.status is ProviderStatus.UNQUALIFIED
    assert result.items == ()



def test_school_regime_compatibility_is_explicit_and_ai_is_not_a_regime_authority():
    assert school_regime_fit("TREND_MOMENTUM", "TRENDING") is True
    assert school_regime_fit("TREND_MOMENTUM", "RANGING") is False
    assert school_regime_fit("VOLATILITY_BREAKOUT", "HIGH_VOLATILITY") is True
    assert school_regime_fit("AI_TECHNICAL_REVIEW", "TRENDING") is False
    assert school_regime_fit("RANGE_MEAN_REVERSION", "RANGING") is True
    assert school_regime_fit("RANGE_MEAN_REVERSION", "TRENDING") is False
    assert school_regime_fit("SMC_LIQUIDITY_SWEEP", "TRANSITION") is True



def test_smc_school_requires_confirmed_swing_sweep_and_close_reclaim():
    provider = DeterministicSchoolProvider("SMC_LIQUIDITY_SWEEP")
    bars = make_sweep_bars()
    evidence = provider.fetch(
        symbol="EURUSD", timeframe=BarTimeframe.M5, bars=bars, timeout_seconds=1
    ).items[0]
    assert evidence.outcome is AgentOutcome.READY
    assert evidence.direction == "BEARISH"
    assert evidence.invalidation_price > bars[-1].close
    assert any("CONFIRMED_HIGH_SWEPT" in claim for claim in evidence.evidence)


def test_range_mean_reversion_school_is_a_distinct_rule_family():
    provider = DeterministicSchoolProvider("RANGE_MEAN_REVERSION")
    bars = make_flat_bars_with_final_drop()
    evidence = provider.fetch(
        symbol="EURUSD", timeframe=BarTimeframe.M5, bars=bars, timeout_seconds=1
    ).items[0]
    assert evidence.outcome is AgentOutcome.READY
    assert evidence.direction == "BULLISH"
    assert evidence.invalidation_price < bars[-1].close
