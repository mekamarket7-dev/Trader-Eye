"""Regime-aware school selection with explicit data prerequisites."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from trader_eye_domain.regime import MarketRegime


class AnalysisSchool(StrEnum):
    PRICE_ACTION = "PRICE_ACTION"
    ELLIOTT = "ELLIOTT"
    FIBONACCI = "FIBONACCI"
    TECHNICAL = "TECHNICAL"
    SMC_LIQUIDITY = "SMC_LIQUIDITY"
    WYCKOFF = "WYCKOFF"
    TPO_PROFILE = "TPO_PROFILE"
    VOLUME_PROFILE = "VOLUME_PROFILE"
    ORDER_FLOW = "ORDER_FLOW"
    MULTI_TIMEFRAME = "MULTI_TIMEFRAME"
    NEWS_EVENT = "NEWS_EVENT"
    MACRO = "MACRO"
    SCALPING_COST = "SCALPING_COST"


class DataCapability(StrEnum):
    OHLC = "OHLC"
    PER_PRICE_VOLUME = "PER_PRICE_VOLUME"
    BID_ASK_VOLUME = "BID_ASK_VOLUME"
    QUALIFIED_NEWS_FEED = "QUALIFIED_NEWS_FEED"
    QUALIFIED_MACRO_FEED = "QUALIFIED_MACRO_FEED"
    SESSION_CALENDAR = "SESSION_CALENDAR"
    COST_INPUTS = "COST_INPUTS"
    MULTI_TIMEFRAME_HISTORY = "MULTI_TIMEFRAME_HISTORY"


@dataclass(frozen=True, slots=True)
class AnalysisRoutingPlan:
    regime: MarketRegime
    requested_schools: tuple[AnalysisSchool, ...]
    available_schools: tuple[AnalysisSchool, ...]
    unavailable_schools: tuple[AnalysisSchool, ...]
    analysis_permitted: bool
    entry_gate_passed: bool
    entry_gate_reasons: tuple[str, ...]
    limitations: tuple[str, ...]


_REGIME_SCHOOLS = {
    MarketRegime.TRENDING: (
        AnalysisSchool.PRICE_ACTION, AnalysisSchool.ELLIOTT,
        AnalysisSchool.FIBONACCI, AnalysisSchool.TECHNICAL,
        AnalysisSchool.MULTI_TIMEFRAME,
    ),
    MarketRegime.RANGING: (
        AnalysisSchool.PRICE_ACTION, AnalysisSchool.WYCKOFF,
        AnalysisSchool.TPO_PROFILE, AnalysisSchool.TECHNICAL,
    ),
    MarketRegime.BREAKOUT: (
        AnalysisSchool.PRICE_ACTION, AnalysisSchool.SMC_LIQUIDITY,
        AnalysisSchool.TECHNICAL, AnalysisSchool.MULTI_TIMEFRAME,
        AnalysisSchool.NEWS_EVENT, AnalysisSchool.MACRO,
    ),
    MarketRegime.HIGH_VOLATILITY: (
        AnalysisSchool.TECHNICAL, AnalysisSchool.SMC_LIQUIDITY,
        AnalysisSchool.NEWS_EVENT, AnalysisSchool.MACRO, AnalysisSchool.SCALPING_COST,
    ),
    MarketRegime.TRANSITION: (
        AnalysisSchool.PRICE_ACTION, AnalysisSchool.TECHNICAL,
        AnalysisSchool.SMC_LIQUIDITY, AnalysisSchool.MULTI_TIMEFRAME,
    ),
    MarketRegime.UNCERTAIN: (),
}
_REQUIRED_CAPABILITIES = {
    AnalysisSchool.PRICE_ACTION: (DataCapability.OHLC,),
    AnalysisSchool.ELLIOTT: (DataCapability.OHLC,),
    AnalysisSchool.FIBONACCI: (DataCapability.OHLC,),
    AnalysisSchool.TECHNICAL: (DataCapability.OHLC,),
    AnalysisSchool.SMC_LIQUIDITY: (DataCapability.OHLC,),
    AnalysisSchool.WYCKOFF: (DataCapability.OHLC,),
    AnalysisSchool.TPO_PROFILE: (DataCapability.OHLC, DataCapability.SESSION_CALENDAR),
    AnalysisSchool.VOLUME_PROFILE: (DataCapability.PER_PRICE_VOLUME,),
    AnalysisSchool.ORDER_FLOW: (DataCapability.BID_ASK_VOLUME,),
    AnalysisSchool.MULTI_TIMEFRAME: (DataCapability.OHLC, DataCapability.MULTI_TIMEFRAME_HISTORY),
    AnalysisSchool.NEWS_EVENT: (DataCapability.QUALIFIED_NEWS_FEED,),
    AnalysisSchool.MACRO: (DataCapability.QUALIFIED_MACRO_FEED,),
    AnalysisSchool.SCALPING_COST: (DataCapability.COST_INPUTS, DataCapability.SESSION_CALENDAR),
}


def route_analysis_schools(
    regime: MarketRegime,
    *,
    capabilities: frozenset[DataCapability],
    risk_state_ready: bool,
    event_risk_status: str,
    cost_gate_ready: bool,
) -> AnalysisRoutingPlan:
    requested = _REGIME_SCHOOLS[regime]
    available = tuple(
        school for school in requested
        if all(capability in capabilities for capability in _REQUIRED_CAPABILITIES[school])
    )
    unavailable = tuple(school for school in requested if school not in available)
    reasons: list[str] = []
    if regime is MarketRegime.UNCERTAIN:
        reasons.append("MARKET_REGIME_UNCERTAIN")
    if DataCapability.OHLC not in capabilities:
        reasons.append("OHLC_DATA_UNAVAILABLE")
    if not risk_state_ready:
        reasons.append("RISK_STATE_NOT_READY")
    if event_risk_status != "CLEAR":
        reasons.append(f"EVENT_RISK_{event_risk_status}")
    if not cost_gate_ready:
        reasons.append("COST_GATE_NOT_READY")
    if AnalysisSchool.NEWS_EVENT in requested and (
        DataCapability.QUALIFIED_NEWS_FEED not in capabilities
    ):
        reasons.append("QUALIFIED_NEWS_FEED_UNAVAILABLE")
    if AnalysisSchool.MACRO in requested and (
        DataCapability.QUALIFIED_MACRO_FEED not in capabilities
    ):
        reasons.append("QUALIFIED_MACRO_FEED_UNAVAILABLE")
    if AnalysisSchool.SCALPING_COST in requested and (
        DataCapability.COST_INPUTS not in capabilities
        or DataCapability.SESSION_CALENDAR not in capabilities
    ):
        reasons.append("SCALPING_COST_INPUTS_OR_SESSION_CALENDAR_UNAVAILABLE")
    if AnalysisSchool.MULTI_TIMEFRAME in requested and (
        DataCapability.MULTI_TIMEFRAME_HISTORY not in capabilities
    ):
        reasons.append("MULTI_TIMEFRAME_HISTORY_UNAVAILABLE")
    analysis_permitted = (
        regime is not MarketRegime.UNCERTAIN and DataCapability.OHLC in capabilities
    )
    entry_gate_passed = analysis_permitted and not reasons
    return AnalysisRoutingPlan(
        regime, requested, available, unavailable, analysis_permitted,
        entry_gate_passed, tuple(dict.fromkeys(reasons)),
        ("UNAVAILABLE_SCHOOLS_ARE_NOT_SILENTLY_REPLACED",
         "NO_SCHOOL_MAJORITY_VOTE_IS_USED",
         "ROUTING_SELECTS_ANALYSIS_ONLY_AND_DOES_NOT_CREATE_ORDERS"),
    )
