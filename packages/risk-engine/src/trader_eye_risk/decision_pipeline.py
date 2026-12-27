"""Single fail-closed orchestration path from broker evidence to a review-only decision."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, is_dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum, StrEnum
from typing import Any, Callable, Mapping, Protocol, Sequence, cast

from trader_eye_domain.event_risk import EventRiskReport, EventRiskStatus
from trader_eye_domain.market_data import OHLCBar
from trader_eye_domain.models import AccountSnapshot, QuoteSnapshot, SymbolSpec
from trader_eye_domain.multi_timeframe import MultiTimeframeReport, MultiTimeframeStatus
from trader_eye_domain.scenario import ScenarioStatus, ScenarioSynthesisReport

from .assessment import CostAwareRiskAssessment, TradeProposal, assess_trade_with_cost_gate
from .bar_series_quality import BarSeriesQualityReport, evaluate_bar_series_quality
from .cost_model import TradeCostInputs
from .ledger import AccountRiskState
from .market_data_quality import MarketDataQualityReport, evaluate_market_data_quality
from .policy import RiskPolicy


class TradeDecisionOutcome(StrEnum):
    WAIT = "WAIT"
    SAFE_HOLD = "SAFE_HOLD"
    REJECT = "REJECT"
    ELIGIBLE_FOR_DEMO_REVIEW = "ELIGIBLE_FOR_DEMO_REVIEW"


@dataclass(frozen=True, slots=True)
class DecisionTrace:
    """Immutable decision evidence; this object never represents an order intent."""

    decision_id: str
    input_fingerprint: str
    outcome: TradeDecisionOutcome
    reason_codes: tuple[str, ...]
    gate_results: tuple[tuple[str, str], ...]
    decided_at_utc: datetime
    policy_id: str
    policy_version: int
    code_version: str
    model_versions: tuple[tuple[str, str], ...]
    market_data_quality_json: str | None
    bar_series_quality_json: str | None
    risk_cost_evidence_json: str | None
    analysis_evidence_json: str | None
    trace_hash: str


class DecisionTraceRecorder(Protocol):
    def record(self, account_login: int, trace: DecisionTrace) -> None:
        """Persist a trace immutably before a decision is returned."""


@dataclass(frozen=True, slots=True)
class TradeDecisionRequest:
    policy: RiskPolicy
    account: AccountSnapshot
    quote: QuoteSnapshot
    symbol_spec: SymbolSpec
    account_risk_state: AccountRiskState
    proposal: TradeProposal
    cost_inputs: TradeCostInputs
    bars: Sequence[OHLCBar]
    expected_bar_open_times_utc: Sequence[datetime]
    scenario: ScenarioSynthesisReport
    multi_timeframe: MultiTimeframeReport
    event_risk: EventRiskReport
    now_utc: datetime
    margin_calculator: Callable[[str, str, Decimal, Decimal], Decimal] | None
    trace_recorder: DecisionTraceRecorder | None = None
    code_version: str = "decision-pipeline-v1"
    model_versions: tuple[tuple[str, str], ...] = ()
    max_market_data_age_seconds: int = 5
    max_latest_bar_age_seconds: int = 300
    max_analysis_age_seconds: int = 60
    max_event_feed_age_seconds: int = 900


@dataclass(frozen=True, slots=True)
class TradeDecisionResult:
    outcome: TradeDecisionOutcome
    reason_codes: tuple[str, ...]
    trace: DecisionTrace
    risk_and_cost: CostAwareRiskAssessment | None
    market_data_quality: MarketDataQualityReport | None
    bar_series_quality: BarSeriesQualityReport | None
    trace_persisted: bool


def _utc(value: datetime) -> bool:
    return (
        value.tzinfo is not None
        and value.utcoffset() is not None
        and value.utcoffset() == timezone.utc.utcoffset(value)
    )


def _canonical(value: object) -> object:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value):
        return {key: _canonical(item) for key, item in asdict(cast(Any, value)).items()}
    if isinstance(value, Mapping):
        return {
            str(key): _canonical(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (tuple, list)):
        return [_canonical(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"unsupported value in decision fingerprint: {type(value).__name__}")


def _digest(value: object) -> str:
    encoded = json.dumps(
        _canonical(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _build_trace(
    request: TradeDecisionRequest,
    outcome: TradeDecisionOutcome,
    reasons: tuple[str, ...],
    gates: tuple[tuple[str, str], ...],
    market_quality: MarketDataQualityReport | None = None,
    bars_quality: BarSeriesQualityReport | None = None,
    risk_and_cost: CostAwareRiskAssessment | None = None,
) -> DecisionTrace:
    fingerprint = _digest(
        {
            "policy": request.policy,
            "account": request.account,
            "quote": request.quote,
            "symbol_spec": request.symbol_spec,
            "account_risk_state": request.account_risk_state,
            "proposal": request.proposal,
            "cost_inputs": request.cost_inputs,
            "bars": tuple(request.bars),
            "expected_bar_open_times_utc": tuple(request.expected_bar_open_times_utc),
            "scenario": request.scenario,
            "multi_timeframe": request.multi_timeframe,
            "event_risk": request.event_risk,
            "now_utc": request.now_utc,
            "model_versions": request.model_versions,
            "decision_config": {
                "code_version": request.code_version,
                "max_market_data_age_seconds": request.max_market_data_age_seconds,
                "max_latest_bar_age_seconds": request.max_latest_bar_age_seconds,
                "max_analysis_age_seconds": request.max_analysis_age_seconds,
                "max_event_feed_age_seconds": request.max_event_feed_age_seconds,
            },
        }
    )
    market_quality_json = (
        json.dumps(_canonical(market_quality), sort_keys=True, separators=(",", ":"))
        if market_quality is not None
        else None
    )
    bars_quality_json = (
        json.dumps(_canonical(bars_quality), sort_keys=True, separators=(",", ":"))
        if bars_quality is not None
        else None
    )
    risk_cost_json = (
        json.dumps(_canonical(risk_and_cost), sort_keys=True, separators=(",", ":"))
        if risk_and_cost is not None
        else None
    )
    analysis_evidence_json = json.dumps(
        _canonical(
            {
                "scenario": request.scenario,
                "multi_timeframe": request.multi_timeframe,
                "event_risk": request.event_risk,
            }
        ),
        sort_keys=True,
        separators=(",", ":"),
    )
    payload = {
        "input_fingerprint": fingerprint,
        "outcome": outcome.value,
        "reason_codes": reasons,
        "gate_results": gates,
        "decided_at_utc": request.now_utc,
        "policy_id": request.policy.policy_id,
        "policy_version": request.policy.version,
        "code_version": request.code_version,
        "model_versions": request.model_versions,
        "market_data_quality_json": market_quality_json,
        "bar_series_quality_json": bars_quality_json,
        "risk_cost_evidence_json": risk_cost_json,
        "analysis_evidence_json": analysis_evidence_json,
    }
    trace_hash = _digest(payload)
    return DecisionTrace(
        decision_id=trace_hash,
        input_fingerprint=fingerprint,
        outcome=outcome,
        reason_codes=reasons,
        gate_results=gates,
        decided_at_utc=request.now_utc,
        policy_id=request.policy.policy_id,
        policy_version=request.policy.version,
        code_version=request.code_version,
        model_versions=request.model_versions,
        market_data_quality_json=market_quality_json,
        bar_series_quality_json=bars_quality_json,
        risk_cost_evidence_json=risk_cost_json,
        analysis_evidence_json=analysis_evidence_json,
        trace_hash=trace_hash,
    )


def _result(
    request: TradeDecisionRequest,
    outcome: TradeDecisionOutcome,
    reasons: Sequence[str],
    gates: Sequence[tuple[str, str]],
    *,
    risk_and_cost: CostAwareRiskAssessment | None = None,
    market_quality: MarketDataQualityReport | None = None,
    bars_quality: BarSeriesQualityReport | None = None,
) -> TradeDecisionResult:
    unique_reasons = tuple(dict.fromkeys(reason for reason in reasons if reason))
    final_gates = tuple(gates)
    if request.trace_recorder is None:
        if outcome is TradeDecisionOutcome.ELIGIBLE_FOR_DEMO_REVIEW:
            outcome = TradeDecisionOutcome.SAFE_HOLD
        unique_reasons = tuple(
            dict.fromkeys((*unique_reasons, "DECISION_TRACE_RECORDER_UNAVAILABLE"))
        )
        final_gates += (("audit_trace", "RECORDER_UNAVAILABLE"),)
        trace = _build_trace(
            request,
            outcome,
            unique_reasons,
            final_gates,
            market_quality,
            bars_quality,
            risk_and_cost,
        )
        persisted = False
    else:
        trace = _build_trace(
            request,
            outcome,
            unique_reasons,
            final_gates,
            market_quality,
            bars_quality,
            risk_and_cost,
        )
        try:
            request.trace_recorder.record(request.account.login, trace)
            persisted = True
        except Exception:
            if outcome is TradeDecisionOutcome.ELIGIBLE_FOR_DEMO_REVIEW:
                outcome = TradeDecisionOutcome.SAFE_HOLD
            unique_reasons = tuple(
                dict.fromkeys((*unique_reasons, "DECISION_TRACE_PERSISTENCE_FAILED"))
            )
            final_gates += (("audit_trace", "PERSISTENCE_FAILED"),)
            trace = _build_trace(
                request,
                outcome,
                unique_reasons,
                final_gates,
                market_quality,
                bars_quality,
                risk_and_cost,
            )
            try:
                request.trace_recorder.record(request.account.login, trace)
                persisted = True
            except Exception:
                persisted = False
    if outcome is not TradeDecisionOutcome.ELIGIBLE_FOR_DEMO_REVIEW and not unique_reasons:
        unique_reasons = ("DECISION_BLOCKED_WITHOUT_REASON",)
        trace = _build_trace(
            request,
            outcome,
            unique_reasons,
            final_gates,
            market_quality,
            bars_quality,
            risk_and_cost,
        )
        if request.trace_recorder is not None:
            try:
                request.trace_recorder.record(request.account.login, trace)
                persisted = True
            except Exception:
                persisted = False
    return TradeDecisionResult(
        outcome, unique_reasons, trace, risk_and_cost, market_quality, bars_quality, persisted
    )


def evaluate_trade_decision(request: TradeDecisionRequest) -> TradeDecisionResult:
    """Evaluate every required gate in order; no branch submits or authorizes an order.

    Trusted account/risk/policy inputs are supplied separately from the bounded
    directional proposal. Analysis evidence can only narrow eligibility; it
    cannot set account metrics, risk budget, volume, or broker execution state.
    """
    gates: list[tuple[str, str]] = []
    if not _utc(request.now_utc):
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("DECISION_CLOCK_NOT_UTC",),
            (("clock", "FAILED"),),
        )
    if any(
        len(item) != 2 or not all(isinstance(part, str) and part.strip() for part in item)
        for item in request.model_versions
    ) or len({item[0] for item in request.model_versions}) != len(request.model_versions):
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("MODEL_VERSION_EVIDENCE_INVALID",),
            (("model_versions", "FAILED"),),
        )
    if (
        not request.code_version.strip()
        or type(request.max_market_data_age_seconds) is not int
        or request.max_market_data_age_seconds <= 0
        or type(request.max_latest_bar_age_seconds) is not int
        or request.max_latest_bar_age_seconds <= 0
        or type(request.max_analysis_age_seconds) is not int
        or request.max_analysis_age_seconds <= 0
        or type(request.max_event_feed_age_seconds) is not int
        or request.max_event_feed_age_seconds <= 0
    ):
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("DECISION_POLICY_INPUT_INVALID",),
            (("request", "FAILED"),),
        )
    symbol = request.proposal.symbol
    if (
        not symbol
        or symbol != symbol.upper()
        or request.quote.symbol != symbol
        or request.symbol_spec.symbol != symbol
        or request.event_risk.symbol != symbol
        or request.cost_inputs.symbol != symbol
    ):
        return _result(
            request,
            TradeDecisionOutcome.REJECT,
            ("DECISION_SYMBOL_IDENTITY_MISMATCH",),
            (("identity", "REJECTED"),),
        )

    try:
        market_quality = evaluate_market_data_quality(
            required_symbols=(symbol,),
            quotes={symbol: request.quote},
            symbol_specs={symbol: request.symbol_spec},
            now_utc=request.now_utc,
            max_quote_capture_age_seconds=request.max_market_data_age_seconds,
            max_quote_source_age_seconds=request.max_market_data_age_seconds,
            max_symbol_spec_age_seconds=30,
            max_spread_points=request.policy.max_spread_points,
        )
    except (TypeError, ValueError, ArithmeticError):
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("MARKET_DATA_GATE_INPUT_INVALID",),
            (("market_data", "FAILED"),),
        )
    gates.append(("market_data", market_quality.status.value))
    if not market_quality.is_usable:
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            market_quality.reason_codes,
            gates,
            market_quality=market_quality,
        )

    if not request.expected_bar_open_times_utc:
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("BROKER_SESSION_EXPECTED_BAR_CALENDAR_MISSING",),
            gates,
            market_quality=market_quality,
        )

    try:
        bars_quality = evaluate_bar_series_quality(
            symbol=symbol,
            bars=request.bars,
            expected_open_times_utc=request.expected_bar_open_times_utc,
            now_utc=request.now_utc,
            max_latest_bar_age_seconds=request.max_latest_bar_age_seconds,
        )
    except (TypeError, ValueError, ArithmeticError):
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("BAR_SERIES_GATE_INPUT_INVALID",),
            gates + [("bar_series", "FAILED")],
            market_quality=market_quality,
        )
    gates.append(("bar_series", "READY" if bars_quality.is_usable else "REJECTED"))
    if not bars_quality.is_usable:
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            bars_quality.reason_codes,
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    if not request.bars or any(bar.symbol != symbol for bar in request.bars):
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("BAR_SYMBOL_MISMATCH",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )

    for name, observed_at in (
        ("scenario", request.scenario.as_of_utc),
        ("multi_timeframe", request.multi_timeframe.as_of_utc),
        ("event_risk", request.event_risk.evaluated_at_utc),
    ):
        if not _utc(observed_at):
            return _result(
                request,
                TradeDecisionOutcome.SAFE_HOLD,
                (f"{name.upper()}_TIMESTAMP_INVALID",),
                gates,
                market_quality=market_quality,
                bars_quality=bars_quality,
            )
        age = (request.now_utc - observed_at).total_seconds()
        if age < -2 or age > request.max_analysis_age_seconds:
            return _result(
                request,
                TradeDecisionOutcome.WAIT,
                (f"{name.upper()}_STALE_OR_FUTURE",),
                gates,
                market_quality=market_quality,
                bars_quality=bars_quality,
            )

    gates.append(("scenario", request.scenario.status.value))
    if request.scenario.status is not ScenarioStatus.CANDIDATE:
        return _result(
            request,
            TradeDecisionOutcome.WAIT,
            request.scenario.limitations or ("ANALYSIS_SCENARIO_NOT_READY",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    if (
        len(set(request.scenario.independent_groups)) < 2
        or not request.scenario.supporting_agents
        or not request.scenario.evidence
    ):
        return _result(
            request,
            TradeDecisionOutcome.WAIT,
            ("SCENARIO_INDEPENDENT_EVIDENCE_INCOMPLETE",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    if request.scenario.direction not in {"BULLISH", "BEARISH"}:
        return _result(
            request,
            TradeDecisionOutcome.WAIT,
            ("SCENARIO_DIRECTION_NOT_ACTIONABLE",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    expected_side = "BUY" if request.scenario.direction == "BULLISH" else "SELL"
    if request.proposal.side != expected_side:
        return _result(
            request,
            TradeDecisionOutcome.REJECT,
            ("AI_PROPOSAL_DIRECTION_CONFLICTS_WITH_ANALYSIS",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )

    gates.append(("multi_timeframe", request.multi_timeframe.status.value))
    if (
        request.multi_timeframe.status is not MultiTimeframeStatus.ALIGNED
        or request.multi_timeframe.direction != request.scenario.direction
        or len(set(request.multi_timeframe.ready_timeframes)) < 2
        or request.multi_timeframe.neutral_timeframes
        or request.multi_timeframe.conflicting_timeframes
    ):
        return _result(
            request,
            TradeDecisionOutcome.WAIT,
            ("MULTI_TIMEFRAME_NOT_ALIGNED_WITH_SCENARIO",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )

    gates.append(("event_risk", request.event_risk.status.value))
    if (
        not request.event_risk.feed_source
        or type(request.event_risk.feed_age_seconds) is not int
        or request.event_risk.feed_age_seconds < 0
        or request.event_risk.feed_age_seconds > request.max_event_feed_age_seconds
        or request.event_risk.decision_role != "CLEAR"
    ) and request.event_risk.status is EventRiskStatus.CLEAR:
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("EVENT_CLEAR_STATUS_LACKS_QUALIFIED_FRESH_FEED_EVIDENCE",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    if request.event_risk.status is EventRiskStatus.UNKNOWN:
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            request.event_risk.reason_codes or ("EVENT_RISK_UNKNOWN",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    if request.event_risk.status is EventRiskStatus.BLACKOUT:
        return _result(
            request,
            TradeDecisionOutcome.REJECT,
            request.event_risk.reason_codes or ("EVENT_BLACKOUT_ACTIVE",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    if request.event_risk.status is EventRiskStatus.CAUTION:
        return _result(
            request,
            TradeDecisionOutcome.WAIT,
            request.event_risk.reason_codes or ("EVENT_RISK_CAUTION",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    if request.event_risk.status is not EventRiskStatus.CLEAR:
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("EVENT_RISK_STATUS_INVALID",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )

    if request.proposal.target_price is None:
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("TRADE_PROPOSAL_TARGET_PRICE_MISSING",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    spread = (request.quote.ask - request.quote.bid) / request.symbol_spec.point
    if spread != spread.to_integral_value():
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("SPREAD_NOT_EXACTLY_REPRESENTABLE_IN_BROKER_POINTS",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    max_spread = request.policy.max_spread_points
    if max_spread != max_spread.to_integral_value():
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("POLICY_SPREAD_LIMIT_NOT_INTEGER_POINTS",),
            gates,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    quote_age_ms = int((request.now_utc - request.quote.captured_at_utc).total_seconds() * 1000)
    authoritative_cost_inputs = replace(
        request.cost_inputs,
        symbol=symbol,
        direction=request.proposal.side,
        account_currency=request.account.currency,
        tick_value_currency=request.account.currency,
        entry_price=request.proposal.entry_price,
        stop_price=request.proposal.stop_loss,
        target_price=request.proposal.target_price,
        point_size=request.symbol_spec.point,
        tick_size=request.symbol_spec.tick_size,
        tick_value_loss_per_lot=request.symbol_spec.tick_value,
        spread_points=int(spread),
        max_spread_points=int(max_spread),
        quote_age_ms=quote_age_ms,
        news_blackout_active=False,
    )
    gates.append(("risk_authority", "RUNNING"))
    try:
        risk_and_cost = assess_trade_with_cost_gate(
            request.policy,
            request.account,
            request.quote,
            request.symbol_spec,
            request.account_risk_state,
            request.proposal,
            authoritative_cost_inputs,
            request.now_utc,
            request.max_market_data_age_seconds,
            request.margin_calculator,
        )
    except (TypeError, ValueError, ArithmeticError):
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("RISK_COST_GATE_INPUT_INVALID",),
            gates + [("risk_cost", "FAILED")],
            market_quality=market_quality,
            bars_quality=bars_quality,
        )

    risk_decision = risk_and_cost.risk_assessment.decision
    gates.append(("risk_authority", risk_decision.verdict.value))
    cost_report = risk_and_cost.cost_report
    if cost_report is None:
        gates.append(("cost_gate", "NOT_RUN"))
    else:
        gates.append(("cost_gate", cost_report.status.value))
        if cost_report.status.value != "APPROVED":
            reasons = cost_report.reason_codes or ("COST_GATE_REJECTED",)
            uncertain = any(
                code.startswith(
                    (
                        "MISSING_COST_OR_EXECUTION_INPUT:",
                        "INVALID_DECIMAL_INPUT:",
                        "NON_FINITE_INPUT:",
                        "INVALID_IDENTITY_INPUT:",
                        "INVALID_EXECUTION_METRIC:",
                        "NON_POSITIVE_INPUT:",
                        "NEGATIVE_COST_INPUT:",
                        "SPREAD_POINTS_MUST_BE",
                        "TICK_VALUE_CURRENCY_MISMATCH",
                        "COMMISSION_CURRENCY_MISMATCH",
                        "SWAP_CURRENCY_MISMATCH",
                    )
                )
                or code in {"QUOTE_STALE", "SESSION_STATUS_UNKNOWN", "NEWS_RISK_UNKNOWN"}
                or code.endswith(("_UNKNOWN", "_UNAVAILABLE"))
                for code in reasons
            )
            if "OUTSIDE_ALLOWED_TRADING_SESSION" in reasons:
                outcome = TradeDecisionOutcome.WAIT
            else:
                outcome = (
                    TradeDecisionOutcome.SAFE_HOLD if uncertain else TradeDecisionOutcome.REJECT
                )
            return _result(
                request,
                outcome,
                reasons,
                gates,
                risk_and_cost=risk_and_cost,
                market_quality=market_quality,
                bars_quality=bars_quality,
            )

    if risk_decision.verdict.value == "SAFE_HOLD":
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            risk_decision.reason_codes,
            gates,
            risk_and_cost=risk_and_cost,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    if risk_decision.verdict.value == "REJECT":
        return _result(
            request,
            TradeDecisionOutcome.REJECT,
            risk_decision.reason_codes,
            gates,
            risk_and_cost=risk_and_cost,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )
    if cost_report is None:
        return _result(
            request,
            TradeDecisionOutcome.SAFE_HOLD,
            ("COST_REPORT_MISSING",),
            gates,
            risk_and_cost=risk_and_cost,
            market_quality=market_quality,
            bars_quality=bars_quality,
        )

    gates.append(("execution_authority", "READ_ONLY_NO_ORDER_PERMISSION"))
    return _result(
        request,
        TradeDecisionOutcome.ELIGIBLE_FOR_DEMO_REVIEW,
        (),
        gates,
        risk_and_cost=risk_and_cost,
        market_quality=market_quality,
        bars_quality=bars_quality,
    )
