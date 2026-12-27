"""Deterministic, closed-bar analytical schools and multi-timeframe evidence."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Mapping, Sequence

from trader_eye_agent.providers import ProviderEnvelope
from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.multi_timeframe import TimeframeEvidence
from trader_eye_domain.price_action import analyze_price_action, detect_confirmed_swings
from trader_eye_domain.scenario import AgentEvidence, AgentOutcome, EvidenceQuality
from trader_eye_domain.technical import calculate_technical_indicators


_SCHOOLS = {
    "PRICE_ACTION",
    "TREND_MOMENTUM",
    "VOLATILITY_BREAKOUT",
    "FIBONACCI_RETRACEMENT",
    "SMC_LIQUIDITY_SWEEP",
    "RANGE_MEAN_REVERSION",
}
_ALGORITHM_VERSION = "closed-ohlc-schools-v1"


def school_regime_fit(school: str, regime: str) -> bool:
    """Explicitly constrain each rule family to regimes it was designed to inspect."""
    compatible = {
        "PRICE_ACTION": {"TRENDING", "BREAKOUT", "TRANSITION"},
        "TREND_MOMENTUM": {"TRENDING", "BREAKOUT"},
        "VOLATILITY_BREAKOUT": {"BREAKOUT", "HIGH_VOLATILITY"},
        "FIBONACCI_RETRACEMENT": {"TRENDING", "BREAKOUT"},
        "SMC_LIQUIDITY_SWEEP": {"TRENDING", "RANGING", "BREAKOUT", "TRANSITION"},
        "RANGE_MEAN_REVERSION": {"RANGING"},
    }
    return regime in compatible.get(school.strip().upper(), set())


def _bar_fingerprint(bars: Sequence[OHLCBar], school: str) -> str:
    payload = {
        "algorithm": _ALGORITHM_VERSION,
        "school": school,
        "bars": [
            {
                "time": item.open_time_utc.isoformat(),
                "open": str(item.open),
                "high": str(item.high),
                "low": str(item.low),
                "close": str(item.close),
                "tick_volume": item.tick_volume,
                "spread_points": item.spread_points,
            }
            for item in bars
        ],
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return f"derived:{school.lower()}:{digest}"


def _abstain(
    *,
    agent_id: str,
    school: str,
    group: str,
    model_version: str,
    as_of_utc: datetime,
    source_id: str,
    reason: str,
) -> AgentEvidence:
    return AgentEvidence(
        agent_id=agent_id,
        school=school,
        outcome=AgentOutcome.ABSTAIN,
        direction="NONE",
        independence_group=group,
        regime="UNCLASSIFIED",
        regime_fit=False,
        source_quality=EvidenceQuality.MEDIUM,
        as_of_utc=as_of_utc,
        valid_for_seconds=1,
        model_version=model_version,
        evidence=(reason,),
        counter_evidence=(),
        invalidation_price=None,
        source_ids=(source_id,),
        limitations=("NO_DIRECTIONAL_EDGE_FROM_CONFIGURED_RULES",),
    )


class DeterministicSchoolProvider:
    """One independently versioned analytical rule family over closed broker OHLC.

    These are deterministic technical schools, not independent market-data feeds.
    The evidence explicitly records that limitation; tick volume is never treated
    as centralized volume, order flow, or delta.
    """

    def __init__(self, school: str) -> None:
        normalized = school.strip().upper()
        if normalized not in _SCHOOLS:
            raise ValueError(f"unsupported analytical school: {school}")
        self.school = normalized
        self.provider_id = f"school-{normalized.lower()}-v1"
        self.agent_id = f"{normalized.lower()}-agent"
        self.independence_group = f"deterministic-school:{normalized.lower()}"
        self.model_version = _ALGORITHM_VERSION

    def fetch(
        self,
        *,
        symbol: str,
        timeframe: BarTimeframe,
        bars: Sequence[OHLCBar],
        timeout_seconds: float,
    ) -> ProviderEnvelope[AgentEvidence]:
        del timeout_seconds
        now = datetime.now(timezone.utc)
        if not bars:
            raise ValueError("analytical school requires broker OHLC bars")
        if any(item.symbol != symbol or item.timeframe is not timeframe for item in bars):
            raise ValueError("analytical school bars must match symbol and timeframe")
        if any(not item.is_closed_at_capture or item.close_time_utc > now for item in bars):
            raise ValueError("analytical school rejects forming or future bars")
        ordered = tuple(bars)
        if any(
            left.open_time_utc >= right.open_time_utc
            for left, right in zip(ordered, ordered[1:], strict=False)
        ):
            raise ValueError("analytical school bars must be strictly chronological")
        source_id = _bar_fingerprint(ordered, self.school)
        as_of = ordered[-1].close_time_utc
        evidence = self._analyze(ordered, source_id, as_of)
        evidence = replace(evidence, valid_for_seconds=max(1, timeframe.seconds * 2))
        return ProviderEnvelope(self.provider_id, source_id, now, (evidence,))

    def _analyze(self, bars: tuple[OHLCBar, ...], source_id: str, as_of: datetime) -> AgentEvidence:
        agent_id = self.agent_id
        school = self.school
        group = self.independence_group
        version = self.model_version
        if school == "PRICE_ACTION":
            report = analyze_price_action(bars)
            direction = report.direction.value
            if direction not in {"BULLISH", "BEARISH"}:
                return _abstain(
                    agent_id=agent_id,
                    school=school,
                    group=group,
                    model_version=version,
                    as_of_utc=as_of,
                    source_id=source_id,
                    reason=f"STRUCTURE_{direction};BREAK_{report.break_state.value}",
                )
            swing = report.latest_swing_low if direction == "BULLISH" else report.latest_swing_high
            if swing is None:
                return _abstain(
                    agent_id=agent_id,
                    school=school,
                    group=group,
                    model_version=version,
                    as_of_utc=as_of,
                    source_id=source_id,
                    reason="CONFIRMED_INVALIDATION_SWING_UNAVAILABLE",
                )
            invalidation = swing.price
            claims = report.evidence + (f"INVALIDATION_SWING={invalidation}",)
        elif school == "TREND_MOMENTUM":
            indicators = calculate_technical_indicators(bars)
            last = bars[-1].close
            if last > indicators.ema and indicators.macd_histogram > 0 and indicators.rsi >= 52:
                direction = "BULLISH"
            elif last < indicators.ema and indicators.macd_histogram < 0 and indicators.rsi <= 48:
                direction = "BEARISH"
            else:
                direction = "NEUTRAL"
            if direction == "NEUTRAL":
                return _abstain(
                    agent_id=agent_id,
                    school=school,
                    group=group,
                    model_version=version,
                    as_of_utc=as_of,
                    source_id=source_id,
                    reason="EMA_MACD_RSI_DO_NOT_FORM_DIRECTIONAL_CONFLUENCE",
                )
            invalidation = (
                last - indicators.atr * Decimal("1.5")
                if direction == "BULLISH"
                else last + indicators.atr * Decimal("1.5")
            )
            claims = (
                f"CLOSE={last}",
                f"EMA={indicators.ema}",
                f"RSI={indicators.rsi}",
                f"MACD_HISTOGRAM={indicators.macd_histogram}",
                f"ATR={indicators.atr}",
            )
        elif school == "VOLATILITY_BREAKOUT":
            indicators = calculate_technical_indicators(bars)
            last = bars[-1].close
            if last > indicators.bollinger_upper:
                direction = "BULLISH"
            elif last < indicators.bollinger_lower:
                direction = "BEARISH"
            else:
                return _abstain(
                    agent_id=agent_id,
                    school=school,
                    group=group,
                    model_version=version,
                    as_of_utc=as_of,
                    source_id=source_id,
                    reason="CLOSE_REMAINS_INSIDE_BOLLINGER_ENVELOPE",
                )
            invalidation = (
                last - indicators.atr * Decimal("1.5")
                if direction == "BULLISH"
                else last + indicators.atr * Decimal("1.5")
            )
            claims = (
                f"CLOSE={last}",
                f"BB_UPPER={indicators.bollinger_upper}",
                f"BB_LOWER={indicators.bollinger_lower}",
                f"ATR={indicators.atr}",
            )
        elif school == "FIBONACCI_RETRACEMENT":
            swings = detect_confirmed_swings(bars)
            if len(swings) < 2:
                return _abstain(
                    agent_id=agent_id,
                    school=school,
                    group=group,
                    model_version=version,
                    as_of_utc=as_of,
                    source_id=source_id,
                    reason="INSUFFICIENT_CONFIRMED_SWINGS_FOR_FIBONACCI_RETRACEMENT",
                )
            first, second = swings[-2], swings[-1]
            last = bars[-1].close
            if first.kind == "LOW" and second.kind == "HIGH" and second.price > first.price:
                impulse = second.price - first.price
                lower = second.price - impulse * Decimal("0.618")
                upper = second.price - impulse * Decimal("0.382")
                direction = "BULLISH" if lower <= last <= upper else "NEUTRAL"
                invalidation = first.price
            elif first.kind == "HIGH" and second.kind == "LOW" and first.price > second.price:
                impulse = first.price - second.price
                lower = second.price + impulse * Decimal("0.382")
                upper = second.price + impulse * Decimal("0.618")
                direction = "BEARISH" if lower <= last <= upper else "NEUTRAL"
                invalidation = first.price
            else:
                direction = "NEUTRAL"
                invalidation = None
            if direction == "NEUTRAL" or invalidation is None:
                return _abstain(
                    agent_id=agent_id,
                    school=school,
                    group=group,
                    model_version=version,
                    as_of_utc=as_of,
                    source_id=source_id,
                    reason="NO_CONFIRMED_IMPULSE_WITH_38_2_TO_61_8_RETRACEMENT",
                )
            claims = (
                f"FIB_RETRACEMENT_ZONE={lower}:{upper}",
                f"CLOSE={last}",
                f"IMPULSE_START={first.price}",
                f"IMPULSE_END={second.price}",
            )
        elif school == "SMC_LIQUIDITY_SWEEP":
            swings = detect_confirmed_swings(bars)
            highs = tuple(item for item in swings if item.kind == "HIGH")
            lows = tuple(item for item in swings if item.kind == "LOW")
            last_bar = bars[-1]
            if highs and last_bar.high > highs[-1].price and last_bar.close < highs[-1].price:
                direction = "BEARISH"
                invalidation = last_bar.high
                claims = (
                    f"CONFIRMED_HIGH_SWEPT={highs[-1].price}",
                    f"CLOSE_RECLAIMED_BELOW_SWING={last_bar.close}",
                    f"SWEEP_EXTREME={last_bar.high}",
                )
            elif lows and last_bar.low < lows[-1].price and last_bar.close > lows[-1].price:
                direction = "BULLISH"
                invalidation = last_bar.low
                claims = (
                    f"CONFIRMED_LOW_SWEPT={lows[-1].price}",
                    f"CLOSE_RECLAIMED_ABOVE_SWING={last_bar.close}",
                    f"SWEEP_EXTREME={last_bar.low}",
                )
            else:
                return _abstain(
                    agent_id=agent_id,
                    school=school,
                    group=group,
                    model_version=version,
                    as_of_utc=as_of,
                    source_id=source_id,
                    reason="NO_SWEEP_AND_CLOSE_RECLAIM_OF_CONFIRMED_SWING",
                )
        else:
            indicators = calculate_technical_indicators(bars)
            last = bars[-1].close
            if last < indicators.bollinger_lower and indicators.rsi <= 35:
                direction = "BULLISH"
            elif last > indicators.bollinger_upper and indicators.rsi >= 65:
                direction = "BEARISH"
            else:
                return _abstain(
                    agent_id=agent_id,
                    school=school,
                    group=group,
                    model_version=version,
                    as_of_utc=as_of,
                    source_id=source_id,
                    reason="RANGE_EXTREME_AND_RSI_DIVERGENCE_NOT_CONFIRMED",
                )
            invalidation = (
                last - indicators.atr * Decimal("1.25")
                if direction == "BULLISH"
                else last + indicators.atr * Decimal("1.25")
            )
            claims = (
                f"CLOSE={last}",
                f"RSI={indicators.rsi}",
                f"BB_UPPER={indicators.bollinger_upper}",
                f"BB_LOWER={indicators.bollinger_lower}",
                f"ATR={indicators.atr}",
            )

        if invalidation is None:
            return _abstain(
                agent_id=agent_id, school=school, group=group,
                model_version=version, as_of_utc=as_of, source_id=source_id,
                reason="DIRECTIONAL_EVIDENCE_WITHOUT_INVALIDATION",
            )
        if direction == "BULLISH" and invalidation >= bars[-1].close:
            return _abstain(
                agent_id=agent_id, school=school, group=group,
                model_version=version, as_of_utc=as_of, source_id=source_id,
                reason="BULLISH_INVALIDATION_NOT_BELOW_MARKET",
            )
        if direction == "BEARISH" and invalidation <= bars[-1].close:
            return _abstain(
                agent_id=agent_id, school=school, group=group,
                model_version=version, as_of_utc=as_of, source_id=source_id,
                reason="BEARISH_INVALIDATION_NOT_ABOVE_MARKET",
            )
        return AgentEvidence(
            agent_id=agent_id,
            school=school,
            outcome=AgentOutcome.READY,
            direction=direction,
            independence_group=group,
            regime="UNCLASSIFIED",
            regime_fit=False,
            source_quality=EvidenceQuality.MEDIUM,
            as_of_utc=as_of,
            valid_for_seconds=max(1, bars[-1].timeframe.seconds * 2),
            model_version=version,
            evidence=tuple(claims),
            counter_evidence=("ANALYTICAL_RULE_IS_NOT_A_PROBABILITY_OR_PROFITABILITY_ESTIMATE",),
            invalidation_price=invalidation,
            source_ids=(source_id,),
            limitations=(
                "DERIVED_FROM_SHARED_BROKER_OHLC; NOT_AN_INDEPENDENT_MARKET_DATA_FEED",
                "TICK_VOLUME_IS_NOT_CENTRALIZED_VOLUME_OR_ORDER_FLOW_DELTA",
            ),
        )


def build_timeframe_evidence(
    bars_by_timeframe: Mapping[BarTimeframe, Sequence[OHLCBar]],
    *,
    symbol: str,
    now_utc: datetime | None = None,
) -> tuple[TimeframeEvidence, ...]:
    """Derive conservative MTF evidence from separately fetched closed MT5 bars."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() != timezone.utc.utcoffset(now):
        raise ValueError("now_utc must be normalized to UTC")
    result: list[TimeframeEvidence] = []
    for timeframe, series in sorted(bars_by_timeframe.items(), key=lambda item: item[0].seconds):
        ordered = tuple(series)
        if not ordered:
            continue
        if any(item.symbol != symbol or item.timeframe is not timeframe for item in ordered):
            raise ValueError("MTF bar series must match requested symbol and timeframe")
        if any(not item.is_closed_at_capture or item.close_time_utc > now for item in ordered):
            raise ValueError("MTF evidence rejects forming or future bars")
        if len(ordered) < 35:
            continue
        report = calculate_technical_indicators(ordered)
        close = ordered[-1].close
        if close > report.ema and report.macd_histogram > 0 and report.rsi >= 52:
            direction = "BULLISH"
        elif close < report.ema and report.macd_histogram < 0 and report.rsi <= 48:
            direction = "BEARISH"
        else:
            direction = "NEUTRAL"
        fingerprint = _bar_fingerprint(ordered, f"MTF_{timeframe.value}")
        result.append(
            TimeframeEvidence(
                timeframe=timeframe,
                direction=direction,
                status="READY",
                as_of_utc=ordered[-1].close_time_utc,
                valid_for_seconds=max(1, timeframe.seconds * 2),
                evidence_ids=(fingerprint,),
            )
        )
    return tuple(result)
