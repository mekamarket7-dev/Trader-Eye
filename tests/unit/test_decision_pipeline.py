import json
from dataclasses import replace

import pytest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_domain.event_risk import EventRiskReport, EventRiskStatus, evaluate_event_risk
from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.models import AccountSnapshot, QuoteSnapshot, SymbolSpec
from trader_eye_domain.multi_timeframe import (
    MultiTimeframeReport,
    MultiTimeframeStatus,
    evaluate_multi_timeframe,
)
from trader_eye_agent.school_analysis import build_timeframe_evidence
from trader_eye_domain.scenario import (
    AgentEvidence,
    AgentOutcome,
    EvidenceQuality,
    ScenarioStatus,
    ScenarioSynthesisReport,
    synthesize_scenario,
)
from trader_eye_persistence.decision_trace_store import SQLiteDecisionTraceStore
from trader_eye_risk.assessment import TradeProposal
from trader_eye_risk.cost_model import TradeCostInputs
from trader_eye_risk.decision_pipeline import (
    TradeDecisionOutcome,
    TradeDecisionRequest,
    evaluate_trade_decision,
)
from trader_eye_risk.ledger import AccountRiskState, RiskLedgerStatus
from trader_eye_risk.policy import RiskPolicy


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


class MemoryTraceRecorder:
    def __init__(self):
        self.traces = {}

    def record(self, account_login, trace):
        self.traces[trace.decision_id] = (account_login, trace)


class FailingTraceRecorder:
    def record(self, account_login, trace):
        raise OSError("trace store unavailable")


def request(**overrides):
    policy = RiskPolicy(
        policy_id="test-policy",
        version=1,
        account_login=123456,
        broker_server="Demo-Server",
        issued_at_utc=NOW - timedelta(minutes=1),
        expires_at_utc=NOW + timedelta(hours=1),
        allowed_symbols=("EURUSD",),
        risk_per_trade_fraction=Decimal("0.01"),
        max_daily_loss_fraction=Decimal("0.03"),
        max_drawdown_fraction=Decimal("0.10"),
        max_spread_points=Decimal("30"),
        max_margin_utilization_fraction=Decimal("0.50"),
        max_total_open_risk_fraction=Decimal("0.02"),
        max_symbol_open_risk_fraction=Decimal("0.015"),
        max_open_positions=3,
    )
    account = AccountSnapshot(
        login=123456,
        server="Demo-Server",
        currency="USD",
        balance=Decimal("10000"),
        equity=Decimal("10000"),
        margin=Decimal("0"),
        margin_free=Decimal("10000"),
        leverage=100,
        captured_at_utc=NOW,
    )
    quote = QuoteSnapshot(
        symbol="EURUSD",
        bid=Decimal("1.09990"),
        ask=Decimal("1.10000"),
        time_msc=int(NOW.timestamp() * 1000),
        captured_at_utc=NOW,
    )
    spec = SymbolSpec(
        symbol="EURUSD",
        digits=5,
        point=Decimal("0.00001"),
        tick_size=Decimal("0.00001"),
        tick_value=Decimal("1"),
        contract_size=Decimal("100000"),
        volume_min=Decimal("0.01"),
        volume_max=Decimal("100"),
        volume_step=Decimal("0.01"),
        trade_mode=4,
        captured_at_utc=NOW,
    )
    state = AccountRiskState(
        status=RiskLedgerStatus.READY,
        policy_id=policy.policy_id,
        policy_version=policy.version,
        reason_codes=(),
        account_currency="USD",
        equity=Decimal("10000"),
        margin_utilization_fraction=Decimal("0"),
        daily_net_pnl=Decimal("0"),
        daily_loss_amount=Decimal("0"),
        daily_loss_fraction=Decimal("0"),
        drawdown_amount=Decimal("0"),
        drawdown_fraction=Decimal("0"),
        open_position_risk=Decimal("0"),
        remaining_daily_risk_capacity=Decimal("500"),
        remaining_drawdown_capacity=Decimal("500"),
        remaining_open_risk_capacity=Decimal("200"),
        open_risk_by_symbol=(),
        new_trade_risk_budget=Decimal("100"),
        open_positions=0,
        calculated_at_utc=NOW,
    )
    proposal = TradeProposal(
        symbol="EURUSD",
        side="BUY",
        entry_price=Decimal("1.10000"),
        stop_loss=Decimal("1.09500"),
        observed_at_utc=NOW,
        target_price=Decimal("1.11000"),
    )
    costs = TradeCostInputs(
        symbol="EURUSD",
        direction="BUY",
        account_currency="BAD",
        tick_value_currency="BAD",
        commission_currency="USD",
        swap_currency="USD",
        entry_price=Decimal("9"),
        stop_price=Decimal("8"),
        target_price=Decimal("10"),
        volume_lots=Decimal("99"),
        point_size=Decimal("9"),
        tick_size=Decimal("9"),
        tick_value_loss_per_lot=Decimal("9"),
        spread_points=999,
        max_spread_points=1,
        commission_per_lot_round_turn=Decimal("7"),
        slippage_points_per_side=Decimal("2"),
        swap_cost_total=Decimal("0"),
        estimated_latency_ms=80,
        max_latency_ms=150,
        quote_age_ms=0,
        max_quote_age_ms=500,
        session_allowed=True,
        news_blackout_active=True,
        minimum_net_reward_to_risk=Decimal("1.5"),
    )
    opened = (NOW - timedelta(minutes=10), NOW - timedelta(minutes=5))
    bars = tuple(
        OHLCBar(
            symbol="EURUSD",
            timeframe=BarTimeframe.M5,
            open_time_utc=stamp,
            open=Decimal("1.1000"),
            high=Decimal("1.1010"),
            low=Decimal("1.0990"),
            close=Decimal("1.1005"),
            tick_volume=100,
            spread_points=10,
            real_volume=0,
            captured_at_utc=NOW,
        )
        for stamp in opened
    )
    scenario = ScenarioSynthesisReport(
        status=ScenarioStatus.CANDIDATE,
        direction="BULLISH",
        active_regime="TRENDING",
        supporting_agents=("technical", "structure"),
        independent_groups=("price", "structure"),
        evidence=("breakout", "higher-low"),
        counter_evidence=("near-resistance",),
        invalidation_levels=(("structure", Decimal("1.0950")),),
        limitations=("SCENARIO_IS_NOT_AN_ORDER_OR_PROBABILITY_ESTIMATE",),
        confidence_status="NOT_AGGREGATED_OR_CALIBRATED",
        decision_role="CONTEXT_ONLY",
        as_of_utc=NOW,
    )
    mtf = MultiTimeframeReport(
        status=MultiTimeframeStatus.ALIGNED,
        direction="BULLISH",
        ready_timeframes=("M5", "H1"),
        directional_timeframes=("M5", "H1"),
        neutral_timeframes=(),
        conflicting_timeframes=(),
        evidence=("NO_MAJORITY_VOTING",),
        decision_role="CONTEXT_ONLY",
        as_of_utc=NOW,
    )
    event = EventRiskReport(
        status=EventRiskStatus.CLEAR,
        symbol="EURUSD",
        matching_events=(),
        reason_codes=("NO_MATCHING_EVENT_IN_WINDOW",),
        feed_source="qualified-test-feed",
        feed_age_seconds=10,
        decision_role="CLEAR",
        evaluated_at_utc=NOW,
    )
    values = {
        "policy": policy,
        "account": account,
        "quote": quote,
        "symbol_spec": spec,
        "account_risk_state": state,
        "proposal": proposal,
        "cost_inputs": costs,
        "bars": bars,
        "expected_bar_open_times_utc": opened,
        "scenario": scenario,
        "multi_timeframe": mtf,
        "event_risk": event,
        "now_utc": NOW,
        "margin_calculator": lambda *_: Decimal("220"),
        "trace_recorder": MemoryTraceRecorder(),
    }
    values.update(overrides)
    return TradeDecisionRequest(**values)


def test_complete_pipeline_returns_review_only_decision_and_uses_authoritative_cost_inputs():
    result = evaluate_trade_decision(request())
    assert result.outcome is TradeDecisionOutcome.ELIGIBLE_FOR_DEMO_REVIEW
    assert result.trace_persisted
    assert result.trace.market_data_quality_json is not None
    assert result.trace.bar_series_quality_json is not None
    assert result.trace.risk_cost_evidence_json is not None
    risk_cost_evidence = json.loads(result.trace.risk_cost_evidence_json)
    assert Decimal(risk_cost_evidence["cost_report"]["gross_reward"]) == Decimal("200")
    assert result.risk_and_cost is not None
    assert result.risk_and_cost.risk_assessment.approved_volume == Decimal("0.20")
    assert result.risk_and_cost.cost_report is not None
    assert result.risk_and_cost.cost_report.gross_stop_risk == Decimal("100.000")
    assert result.risk_and_cost.cost_report.gross_reward == Decimal("200.000")
    assert result.risk_and_cost.cost_report.total_cost == Decimal("4.200")
    assert result.trace.gate_results[-1] == ("execution_authority", "READ_ONLY_NO_ORDER_PERMISSION")


def test_missing_broker_cost_evidence_stops_pipeline_with_safe_hold():
    result = evaluate_trade_decision(
        request(cost_inputs=replace(request().cost_inputs, commission_per_lot_round_turn=None))
    )
    assert result.outcome is TradeDecisionOutcome.SAFE_HOLD
    assert any("MISSING_COST_OR_EXECUTION_INPUT" in code for code in result.reason_codes)


def test_event_feed_unknown_never_reaches_risk_authority():
    selected = request()
    event = replace(
        selected.event_risk,
        status=EventRiskStatus.UNKNOWN,
        reason_codes=("EVENT_FEED_NOT_QUALIFIED",),
        feed_source=None,
        feed_age_seconds=None,
        decision_role="WAIT_EVENT_RISK_UNKNOWN",
    )
    result = evaluate_trade_decision(replace(selected, event_risk=event))
    assert result.outcome is TradeDecisionOutcome.SAFE_HOLD
    assert ("event_risk", "UNKNOWN") in result.trace.gate_results
    assert not any(name == "risk_authority" for name, _ in result.trace.gate_results)


def test_event_blackout_rejects_before_risk_authority():
    selected = request()
    event = replace(
        selected.event_risk,
        status=EventRiskStatus.BLACKOUT,
        reason_codes=("HIGH_IMPACT_EVENT_IN_BLACKOUT_WINDOW",),
        decision_role="BLOCK_NEW_ENTRIES",
    )
    result = evaluate_trade_decision(replace(selected, event_risk=event))
    assert result.outcome is TradeDecisionOutcome.REJECT
    assert not any(name == "risk_authority" for name, _ in result.trace.gate_results)


def test_non_aligned_timeframes_produce_wait_not_a_trade_candidate():
    selected = request()
    mtf = replace(
        selected.multi_timeframe,
        status=MultiTimeframeStatus.CONFLICT,
        direction=None,
        decision_role="WAIT_CONFLICT",
    )
    result = evaluate_trade_decision(replace(selected, multi_timeframe=mtf))
    assert result.outcome is TradeDecisionOutcome.WAIT
    assert "MULTI_TIMEFRAME_NOT_ALIGNED_WITH_SCENARIO" in result.reason_codes


def test_ai_direction_override_is_rejected_without_changing_risk_authority():
    selected = request()
    proposal = replace(
        selected.proposal,
        side="SELL",
        stop_loss=Decimal("1.10500"),
        target_price=Decimal("1.09000"),
    )
    result = evaluate_trade_decision(replace(selected, proposal=proposal))
    assert result.outcome is TradeDecisionOutcome.REJECT
    assert result.reason_codes == ("AI_PROPOSAL_DIRECTION_CONFLICTS_WITH_ANALYSIS",)
    assert result.risk_and_cost is None


def test_stale_or_missing_bars_fail_closed_before_analysis():
    selected = request()
    result = evaluate_trade_decision(replace(selected, bars=()))
    assert result.outcome is TradeDecisionOutcome.SAFE_HOLD
    assert "BAR_SERIES_EMPTY" in result.reason_codes


def test_decision_replay_is_deterministic_for_identical_inputs():
    selected = request()
    first = evaluate_trade_decision(selected)
    second = evaluate_trade_decision(selected)
    assert first.trace.decision_id == second.trace.decision_id
    assert first.trace.input_fingerprint == second.trace.input_fingerprint
    assert first.trace.trace_hash == second.trace.trace_hash


def test_changed_cost_evidence_changes_decision_fingerprint():
    selected = request()
    changed = replace(
        selected,
        cost_inputs=replace(selected.cost_inputs, commission_per_lot_round_turn=Decimal("8")),
    )
    first = evaluate_trade_decision(selected)
    second = evaluate_trade_decision(changed)
    assert first.trace.input_fingerprint != second.trace.input_fingerprint
    assert first.trace.decision_id != second.trace.decision_id


def test_missing_trace_recorder_prevents_eligibility():
    selected = request()
    result = evaluate_trade_decision(replace(selected, trace_recorder=None))
    assert result.outcome is TradeDecisionOutcome.SAFE_HOLD
    assert not result.trace_persisted
    assert "DECISION_TRACE_RECORDER_UNAVAILABLE" in result.reason_codes


def test_trace_store_failure_prevents_eligibility():
    selected = request(trace_recorder=FailingTraceRecorder())
    result = evaluate_trade_decision(selected)
    assert result.outcome is TradeDecisionOutcome.SAFE_HOLD
    assert not result.trace_persisted
    assert "DECISION_TRACE_PERSISTENCE_FAILED" in result.reason_codes


def test_missing_target_price_cannot_pass_cost_reward_gate():
    selected = request()
    proposal = replace(selected.proposal, target_price=None)
    result = evaluate_trade_decision(replace(selected, proposal=proposal))
    assert result.outcome is TradeDecisionOutcome.SAFE_HOLD
    assert result.reason_codes == ("TRADE_PROPOSAL_TARGET_PRICE_MISSING",)


def test_trade_proposal_rejects_target_on_wrong_side_of_entry():
    selected = request()
    with pytest.raises(ValueError, match="target_price must be beyond entry"):
        replace(selected.proposal, target_price=Decimal("1.09000"))


def test_closed_broker_session_returns_wait_not_trade_eligibility():
    selected = request()
    costs = replace(selected.cost_inputs, session_allowed=False)
    result = evaluate_trade_decision(replace(selected, cost_inputs=costs))
    assert result.outcome is TradeDecisionOutcome.WAIT
    assert result.reason_codes == ("OUTSIDE_ALLOWED_TRADING_SESSION",)


def test_cost_currency_mismatch_is_safe_hold_without_fx_conversion():
    selected = request()
    costs = replace(selected.cost_inputs, commission_currency="EUR")
    result = evaluate_trade_decision(replace(selected, cost_inputs=costs))
    assert result.outcome is TradeDecisionOutcome.SAFE_HOLD
    assert result.reason_codes == ("COMMISSION_CURRENCY_MISMATCH",)


def test_closed_broker_bars_analysis_mtf_news_and_audit_form_one_review_only_decision(tmp_path):
    now = datetime.now(timezone.utc)
    selected = request()
    policy = replace(
        selected.policy,
        issued_at_utc=now - timedelta(minutes=1),
        expires_at_utc=now + timedelta(hours=1),
    )
    account = replace(selected.account, captured_at_utc=now)
    quote = replace(
        selected.quote,
        bid=Decimal("1.10000"),
        ask=Decimal("1.10010"),
        time_msc=int(now.timestamp() * 1000),
        captured_at_utc=now,
    )
    symbol_spec = replace(selected.symbol_spec, captured_at_utc=now)
    risk_state = replace(selected.account_risk_state, calculated_at_utc=now)
    proposal = replace(
        selected.proposal,
        entry_price=quote.ask,
        stop_loss=Decimal("1.09510"),
        target_price=Decimal("1.11010"),
        observed_at_utc=now,
    )

    bars_by_timeframe = {}
    for timeframe in (BarTimeframe.M5, BarTimeframe.M15):
        bars = []
        for index in range(60):
            opened = now - timeframe.duration * (60 - index)
            price = Decimal("1.10000") + Decimal(index) * Decimal("0.000005")
            close = price + Decimal("0.00001")
            bars.append(
                OHLCBar(
                    symbol="EURUSD",
                    timeframe=timeframe,
                    open_time_utc=opened,
                    open=price,
                    high=close + Decimal("0.00001"),
                    low=price - Decimal("0.00001"),
                    close=close,
                    tick_volume=100 + index,
                    spread_points=10,
                    real_volume=0,
                    captured_at_utc=now,
                    source="MT5",
                )
            )
        bars_by_timeframe[timeframe] = tuple(bars)

    m5_bars = bars_by_timeframe[BarTimeframe.M5]
    evidence = (
        AgentEvidence(
            agent_id="price-action-school",
            school="PRICE_ACTION",
            outcome=AgentOutcome.READY,
            direction="BULLISH",
            independence_group="deterministic:price-action",
            regime="TRENDING",
            regime_fit=True,
            source_quality=EvidenceQuality.HIGH,
            as_of_utc=now,
            valid_for_seconds=600,
            model_version="school-v1",
            evidence=("confirmed higher-high and higher-low",),
            counter_evidence=("no tick-level order-flow source",),
            invalidation_price=Decimal("1.09500"),
            source_ids=("derived:price-action:fixture",),
        ),
        AgentEvidence(
            agent_id="momentum-school",
            school="TREND_MOMENTUM",
            outcome=AgentOutcome.READY,
            direction="BULLISH",
            independence_group="deterministic:trend-momentum",
            regime="TRENDING",
            regime_fit=True,
            source_quality=EvidenceQuality.MEDIUM,
            as_of_utc=now,
            valid_for_seconds=600,
            model_version="school-v1",
            evidence=("EMA and MACD momentum aligned",),
            counter_evidence=(),
            invalidation_price=Decimal("1.09600"),
            source_ids=("derived:trend-momentum:fixture",),
        ),
    )
    scenario = synthesize_scenario(
        evidence, active_regime="TRENDING", now_utc=now, minimum_independent_groups=2
    )
    mtf = evaluate_multi_timeframe(
        build_timeframe_evidence(bars_by_timeframe, symbol="EURUSD", now_utc=now),
        now_utc=now,
        required_timeframes=(BarTimeframe.M5, BarTimeframe.M15),
    )
    event = evaluate_event_risk(
        symbol="EURUSD",
        events=(),
        feed_source="qualified-fixture-calendar",
        feed_source_qualified=True,
        fetched_at_utc=now,
        now_utc=now,
    )
    trace_recorder = SQLiteDecisionTraceStore(tmp_path / "analysis-decision.sqlite3")
    end_to_end_request = replace(
        selected,
        policy=policy,
        account=account,
        quote=quote,
        symbol_spec=symbol_spec,
        account_risk_state=risk_state,
        proposal=proposal,
        bars=m5_bars,
        expected_bar_open_times_utc=tuple(item.open_time_utc for item in m5_bars),
        scenario=scenario,
        multi_timeframe=mtf,
        event_risk=event,
        now_utc=now,
        trace_recorder=trace_recorder,
    )

    result = evaluate_trade_decision(end_to_end_request)

    assert scenario.status.value == "CANDIDATE"
    assert mtf.status is MultiTimeframeStatus.ALIGNED
    assert event.status is EventRiskStatus.CLEAR
    assert result.outcome is TradeDecisionOutcome.ELIGIBLE_FOR_DEMO_REVIEW
    assert result.trace_persisted is True
    assert trace_recorder.count() == 1
    assert trace_recorder.verify_chain()
    assert result.trace.analysis_evidence_json is not None
    analysis_payload = json.loads(result.trace.analysis_evidence_json)
    assert analysis_payload["scenario"]["status"] == "CANDIDATE"
    assert analysis_payload["multi_timeframe"]["status"] == "ALIGNED"
    assert analysis_payload["event_risk"]["status"] == "CLEAR"
    assert result.trace.market_data_quality_json is not None
    assert result.trace.bar_series_quality_json is not None
    assert result.trace.risk_cost_evidence_json is not None
    assert result.trace.gate_results[-1] == ("execution_authority", "READ_ONLY_NO_ORDER_PERMISSION")
