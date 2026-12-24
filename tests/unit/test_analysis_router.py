from trader_eye_domain.analysis_router import (
    AnalysisSchool,
    DataCapability,
    route_analysis_schools,
)
from trader_eye_domain.regime import MarketRegime


def test_regime_router_selects_only_schools_with_required_data():
    plan = route_analysis_schools(
        MarketRegime.BREAKOUT,
        capabilities=frozenset({
            DataCapability.OHLC, DataCapability.MULTI_TIMEFRAME_HISTORY,
        }),
        risk_state_ready=True,
        event_risk_status="CLEAR",
        cost_gate_ready=True,
    )
    assert AnalysisSchool.PRICE_ACTION in plan.available_schools
    assert AnalysisSchool.NEWS_EVENT in plan.unavailable_schools
    assert plan.analysis_permitted is True
    assert plan.entry_gate_passed is False
    assert "QUALIFIED_NEWS_FEED_UNAVAILABLE" in plan.entry_gate_reasons


def test_uncertain_regime_or_unready_risk_state_prevents_entry():
    plan = route_analysis_schools(
        MarketRegime.UNCERTAIN,
        capabilities=frozenset({DataCapability.OHLC}),
        risk_state_ready=False,
        event_risk_status="UNKNOWN",
        cost_gate_ready=False,
    )
    assert plan.analysis_permitted is False
    assert plan.entry_gate_passed is False
    assert "MARKET_REGIME_UNCERTAIN" in plan.entry_gate_reasons
    assert "RISK_STATE_NOT_READY" in plan.entry_gate_reasons
