"""Read-only snapshot runtime with local observation and reconciliation."""

from dataclasses import asdict, replace
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Mapping, Sequence, cast

from trader_eye_agent.broker import ReadOnlyBroker
from trader_eye_agent.analysis_provider_bundle import AnalysisProviderBundle
from trader_eye_agent.providers import (
    EvidenceProvider,
    MarketEventProvider,
    ProviderGateway,
    ProviderStatus,
)
from trader_eye_agent.local_state.policy_cache import LocalPolicyCache, PolicyCacheError
from trader_eye_domain.models import PositionSnapshot, SystemState
from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.scenario import AgentEvidence, synthesize_scenario
from trader_eye_domain.multi_timeframe import TimeframeEvidence, evaluate_multi_timeframe
from trader_eye_agent.school_analysis import build_timeframe_evidence, school_regime_fit
from trader_eye_domain.event_risk import ScheduledMarketEvent, evaluate_event_risk
from trader_eye_domain.replay import replay_bars
from trader_eye_domain.price_action import analyze_price_action
from trader_eye_domain.regime import RegimeThresholds, classify_market_regime
from trader_eye_domain.technical import calculate_technical_indicators
from trader_eye_risk.policy import RiskPolicy
from trader_eye_risk.broker_evidence import BrokerEvidenceRegistry
from trader_eye_risk.cost_model import TradeCostInputs
from trader_eye_risk.decision_pipeline import (
    TradeDecisionRequest,
    TradeDecisionResult,
    evaluate_trade_decision,
)
from trader_eye_risk.market_data_quality import evaluate_market_data_quality
from trader_eye_risk.bar_series_quality import evaluate_bar_series_quality
from trader_eye_risk.ledger import (
    DealCategory,
    RiskLedgerDeal,
    AccountRiskState,
    RiskLedgerStatus,
    calculate_account_risk_state,
    safe_hold_account_risk_state,
)
from trader_eye_persistence.bar_store import SQLiteOHLCBarStore
from trader_eye_persistence.decision_trace_store import SQLiteDecisionTraceStore
from trader_eye_persistence.history_store import BrokerHistoryConflict, SQLiteBrokerHistoryStore
from trader_eye_persistence.risk_day_state import RiskDayStateUnavailable, SQLiteRiskDayStateStore
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal
from trader_eye_position_management import observe_positions
from trader_eye_reconciliation import reconcile_broker_state, reconcile_positions
from trader_eye_reconciliation.execution_state import ExecutionStateStore


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return value


def _position_from_payload(payload: dict[str, Any]) -> PositionSnapshot:
    return PositionSnapshot(
        ticket=int(payload["ticket"]),
        symbol=str(payload["symbol"]),
        side=str(payload["side"]),
        volume=Decimal(str(payload["volume"])),
        price_open=Decimal(str(payload["price_open"])),
        stop_loss=Decimal(str(payload["stop_loss"])),
        take_profit=Decimal(str(payload["take_profit"])),
        profit=Decimal(str(payload["profit"])),
        time_utc=datetime.fromisoformat(str(payload["time_utc"])),
        position_identifier=(
            int(payload["position_identifier"])
            if payload.get("position_identifier") is not None
            else None
        ),
    )


class ReadOnlyAgentRuntime:
    def __init__(
        self,
        broker: ReadOnlyBroker,
        journal: SQLiteEventJournal,
        symbols: tuple[str, ...],
        execution_state_store: ExecutionStateStore | None = None,
        *,
        risk_day_state_store: SQLiteRiskDayStateStore | None = None,
        history_store: SQLiteBrokerHistoryStore | None = None,
        policy_cache: LocalPolicyCache | None = None,
        history_start_utc: datetime | None = None,
        history_coverage_confirmed: bool = False,
        history_refresh_interval_seconds: int = 60,
        bar_store: SQLiteOHLCBarStore | None = None,
        bar_timeframes: tuple[BarTimeframe, ...] = (),
        bar_history_start_utc: datetime | None = None,
        regime_thresholds: Mapping[str, RegimeThresholds] | None = None,
        decision_trace_store: SQLiteDecisionTraceStore | None = None,
        broker_evidence_registry: BrokerEvidenceRegistry | None = None,
        analysis_provider_bundle: AnalysisProviderBundle | None = None,
    ) -> None:
        normalized = tuple(dict.fromkeys(symbol.strip() for symbol in symbols if symbol.strip()))
        if not normalized:
            raise ValueError("at least one configured symbol is required")
        # Verify the full hash chain once per process start, not every 15-second
        # capture cycle (which would make verification cost grow with journal size).
        journal.verify_integrity()
        self._broker = broker
        self._journal = journal
        self._symbols = normalized
        self._execution_state_store = execution_state_store
        self._risk_day_state_store = risk_day_state_store
        self._history_store = history_store
        self._policy_cache = policy_cache
        if history_start_utc is not None and (
            history_start_utc.tzinfo is None
            or history_start_utc.utcoffset() != timezone.utc.utcoffset(history_start_utc)
        ):
            raise ValueError("history_start_utc must be normalized to UTC")
        if type(history_coverage_confirmed) is not bool:
            raise ValueError("history_coverage_confirmed must be a boolean")
        if history_coverage_confirmed and history_start_utc is None:
            raise ValueError("full-history confirmation requires TRADER_EYE_HISTORY_START_UTC")
        if not 1 <= history_refresh_interval_seconds <= 3600:
            raise ValueError("history_refresh_interval_seconds must be between 1 and 3600")
        self._history_start_utc = history_start_utc
        self._history_coverage_confirmed = history_coverage_confirmed
        self._history_refresh_interval_seconds = history_refresh_interval_seconds
        self._history_cache: tuple[tuple[Any, ...], tuple[Any, ...]] | None = None
        self._history_cache_at: datetime | None = None
        normalized_timeframes = tuple(dict.fromkeys(bar_timeframes))
        if any(not isinstance(item, BarTimeframe) for item in normalized_timeframes):
            raise ValueError("bar_timeframes must contain BarTimeframe values")
        if normalized_timeframes and bar_store is None:
            raise ValueError("bar_store is required when bar history is enabled")
        if bar_history_start_utc is not None and (
            bar_history_start_utc.tzinfo is None
            or bar_history_start_utc.utcoffset() != timezone.utc.utcoffset(bar_history_start_utc)
        ):
            raise ValueError("bar_history_start_utc must be normalized to UTC")
        self._bar_store = bar_store
        self._bar_timeframes = normalized_timeframes
        self._bar_history_start_utc = bar_history_start_utc or datetime.now(
            timezone.utc
        ) - timedelta(days=30)
        self._regime_thresholds = dict(regime_thresholds or {})
        self._decision_trace_store = decision_trace_store
        self._broker_evidence_registry = broker_evidence_registry
        self._analysis_provider_bundle = analysis_provider_bundle
        if decision_trace_store is not None and not decision_trace_store.verify_chain():
            raise ValueError("DECISION_TRACE_STORE_INTEGRITY_FAILURE")
        self._last_decision_context: (
            tuple[RiskPolicy, AccountRiskState, str, int, datetime] | None
        ) = None
        self.state = SystemState.STARTING

    def evaluate_trade_candidate(self, request: TradeDecisionRequest) -> TradeDecisionResult:
        """Evaluate one analysis proposal against fresh broker-owned runtime state.

        This method is read-only. It refreshes the agent snapshot, reloads the
        signed policy, verifies the candidate OHLC against the local broker store,
        then delegates to the fail-closed decision pipeline. No order API exists.
        """
        if self._decision_trace_store is None:
            raise RuntimeError("DECISION_TRACE_STORE_NOT_CONFIGURED")
        if not self._decision_trace_store.verify_chain():
            self.state = SystemState.SAFE_HOLD
            raise RuntimeError("DECISION_TRACE_STORE_INTEGRITY_FAILURE")
        self.capture_once()
        context = self._last_decision_context
        if context is None:
            raise RuntimeError("SIGNED_POLICY_OR_ACCOUNT_RISK_CONTEXT_UNAVAILABLE")
        cached_policy, account_risk_state, server, login, captured_at = context
        now_utc = datetime.now(timezone.utc)
        if (now_utc - captured_at).total_seconds() > 15:
            raise RuntimeError("ACCOUNT_RISK_CONTEXT_STALE")
        symbol = request.proposal.symbol
        if symbol not in self._symbols:
            raise ValueError("candidate symbol is outside the configured agent universe")
        if self._broker_evidence_registry is None:
            raise RuntimeError("BROKER_EVIDENCE_REGISTRY_NOT_CONFIGURED")
        if self._bar_store is None or not request.bars:
            raise RuntimeError("BROKER_OHLC_STORE_OR_CANDIDATE_BARS_UNAVAILABLE")
        timeframe = request.bars[0].timeframe
        if any(bar.symbol != symbol or bar.timeframe is not timeframe for bar in request.bars):
            raise ValueError("candidate bars must share the proposal symbol and timeframe")
        if self._policy_cache is None:
            raise RuntimeError("SIGNED_POLICY_CACHE_NOT_CONFIGURED")
        policy = cast(RiskPolicy, self._policy_cache.load(now_utc=now_utc))
        if policy.policy_id != cached_policy.policy_id or policy.version != cached_policy.version:
            raise RuntimeError("SIGNED_POLICY_CHANGED_DURING_DECISION_CONTEXT")
        if (
            account_risk_state.policy_id != policy.policy_id
            or account_risk_state.policy_version != policy.version
        ):
            raise RuntimeError("ACCOUNT_RISK_CONTEXT_POLICY_MISMATCH")
        self._broker.connect()
        try:
            if not self._broker.is_connected():
                raise RuntimeError("broker did not report a healthy connection")
            account = self._broker.account_snapshot()
            if account.login != login or account.server != server:
                raise RuntimeError("BROKER_ACCOUNT_IDENTITY_CHANGED")
            if self._broker_evidence_registry.broker_server != account.server:
                raise RuntimeError("BROKER_EVIDENCE_SERVER_MISMATCH")
            cost_profile = self._broker_evidence_registry.cost_profile(
                symbol, account.currency, now_utc
            )
            if cost_profile is None:
                raise RuntimeError("BROKER_CALIBRATED_COST_PROFILE_UNAVAILABLE")
            session_allowed = self._broker_evidence_registry.session_calendar.session_allowed(
                now_utc
            )
            if session_allowed is None:
                raise RuntimeError("BROKER_SESSION_CALENDAR_UNAVAILABLE_OR_STALE")
            quote = self._broker.quote(symbol)
            symbol_spec = self._broker.symbol_spec(symbol)
            terms = cost_profile.terms
            trusted_cost_inputs = TradeCostInputs(
                symbol=symbol,
                direction=request.proposal.side,
                account_currency=account.currency,
                tick_value_currency=account.currency,
                commission_currency=terms.commission_currency,
                swap_currency=terms.swap_currency,
                entry_price=request.proposal.entry_price,
                stop_price=request.proposal.stop_loss,
                target_price=request.proposal.target_price or request.proposal.entry_price,
                volume_lots=symbol_spec.volume_min,
                point_size=symbol_spec.point,
                tick_size=symbol_spec.tick_size,
                tick_value_loss_per_lot=symbol_spec.tick_value,
                spread_points=0,
                max_spread_points=int(policy.max_spread_points),
                commission_per_lot_round_turn=terms.commission_per_lot_round_turn,
                slippage_points_per_side=terms.slippage_points_per_side,
                swap_cost_total=terms.swap_cost_total,
                estimated_latency_ms=terms.estimated_latency_ms,
                max_latency_ms=terms.max_latency_ms,
                quote_age_ms=0,
                max_quote_age_ms=terms.max_quote_age_ms,
                session_allowed=session_allowed,
                news_blackout_active=False,
                minimum_net_reward_to_risk=terms.minimum_net_reward_to_risk,
            )
            account_key = f"{account.server}|{account.login}"
            stored_bars = self._bar_store.load(
                account_key, symbol, timeframe, request.bars[0].open_time_utc, now_utc
            )
            if tuple(stored_bars) != tuple(request.bars):
                raise RuntimeError("CANDIDATE_BARS_DO_NOT_MATCH_DURABLE_BROKER_HISTORY")
            trusted_request = replace(
                request,
                policy=policy,
                account=account,
                quote=quote,
                symbol_spec=symbol_spec,
                account_risk_state=account_risk_state,
                cost_inputs=trusted_cost_inputs,
                bars=stored_bars,
                now_utc=now_utc,
                margin_calculator=self._broker.calculate_margin,
                trace_recorder=self._decision_trace_store,
            )
            result = evaluate_trade_decision(trusted_request)
            self._journal.append(
                "TRADE_DECISION_TRACE", cast(dict[str, Any], _json_value(asdict(result.trace)))
            )
            return result
        finally:
            self._broker.close()

    def evaluate_analyzed_candidate(
        self,
        request: TradeDecisionRequest,
        *,
        agent_evidence: Sequence[AgentEvidence],
        timeframe_evidence: Sequence[TimeframeEvidence],
        scheduled_events: Sequence[ScheduledMarketEvent],
        event_feed_source: str | None,
        event_feed_source_qualified: bool,
        event_feed_fetched_at_utc: datetime | None,
        required_schools: tuple[str, ...] = (),
        required_timeframes: tuple[BarTimeframe, ...] = (),
        minimum_independent_groups: int = 2,
        max_event_feed_age_seconds: int = 900,
        pre_event_blackout_seconds: int = 1800,
        post_event_blackout_seconds: int = 900,
        provider_failure_reasons: tuple[str, ...] = (),
    ) -> TradeDecisionResult:
        """Build scenario, MTF and event evidence from qualified inputs, then evaluate.

        The regime is recalculated from closed broker bars using locally configured
        per-symbol/timeframe calibration. This wrapper does not fetch news or call an LLM.
        """
        if not request.bars:
            raise RuntimeError("ANALYSIS_REQUIRES_CLOSED_BROKER_BARS")
        symbol = request.proposal.symbol
        timeframe = request.bars[-1].timeframe
        if any(bar.symbol != symbol or bar.timeframe is not timeframe for bar in request.bars):
            raise ValueError("analysis bars must match the candidate symbol and timeframe")
        thresholds = self._regime_thresholds.get(f"{symbol}|{timeframe.value}")
        if thresholds is None:
            raise RuntimeError("MARKET_REGIME_CALIBRATION_UNAVAILABLE")
        now_utc = datetime.now(timezone.utc)
        regime_report = classify_market_regime(request.bars, thresholds)
        scenario = synthesize_scenario(
            agent_evidence,
            active_regime=regime_report.regime.value,
            now_utc=now_utc,
            required_schools=required_schools,
            minimum_independent_groups=minimum_independent_groups,
        )
        evidence_audit = json.dumps(
            _json_value([asdict(item) for item in agent_evidence]),
            sort_keys=True,
            separators=(",", ":"),
        )
        scenario = replace(
            scenario,
            limitations=scenario.limitations
            + (f"ALL_AGENT_EVIDENCE_AUDIT_JSON={evidence_audit}",)
            + provider_failure_reasons,
        )
        multi_timeframe = evaluate_multi_timeframe(
            timeframe_evidence, now_utc=now_utc, required_timeframes=required_timeframes
        )
        event_risk = evaluate_event_risk(
            symbol=symbol,
            events=scheduled_events,
            feed_source=event_feed_source,
            feed_source_qualified=event_feed_source_qualified,
            fetched_at_utc=event_feed_fetched_at_utc,
            now_utc=now_utc,
            max_feed_age_seconds=max_event_feed_age_seconds,
            pre_event_seconds=pre_event_blackout_seconds,
            post_event_seconds=post_event_blackout_seconds,
        )
        model_versions = tuple(
            sorted({(item.agent_id, item.model_version) for item in agent_evidence})
        )
        integrated_request = replace(
            request,
            scenario=scenario,
            multi_timeframe=multi_timeframe,
            event_risk=event_risk,
            now_utc=now_utc,
            model_versions=model_versions,
            max_event_feed_age_seconds=max_event_feed_age_seconds,
        )
        return self.evaluate_trade_candidate(integrated_request)

    def evaluate_configured_candidate(
        self,
        request: TradeDecisionRequest,
        *,
        timeframe_bars: Mapping[BarTimeframe, Sequence[OHLCBar]] | None = None,
    ) -> TradeDecisionResult:
        """Evaluate through the startup-configured, read-only provider bundle."""
        bundle = self._analysis_provider_bundle
        if bundle is None:
            raise RuntimeError("ANALYSIS_PROVIDER_BUNDLE_NOT_CONFIGURED")
        return self.evaluate_with_providers(
            request,
            provider_gateway=bundle.gateway,
            evidence_providers=bundle.evidence_providers,
            event_provider=bundle.event_provider,
            timeframe_bars=timeframe_bars,
        )

    def evaluate_with_providers(
        self,
        request: TradeDecisionRequest,
        *,
        provider_gateway: ProviderGateway,
        evidence_providers: Sequence[EvidenceProvider],
        event_provider: MarketEventProvider,
        timeframe_evidence: Sequence[TimeframeEvidence] = (),
        timeframe_bars: Mapping[BarTimeframe, Sequence[OHLCBar]] | None = None,
        required_schools: tuple[str, ...] = (),
        required_timeframes: tuple[BarTimeframe, ...] = (),
        minimum_independent_groups: int = 2,
        max_event_feed_age_seconds: int = 900,
        pre_event_blackout_seconds: int = 1800,
        post_event_blackout_seconds: int = 900,
    ) -> TradeDecisionResult:
        """Collect qualified provider inputs, then run the single read-only decision path.

        Failed/stale providers contribute no evidence. Their reason codes are
        preserved in the scenario trace; an unavailable event feed is UNKNOWN
        and therefore blocks candidate eligibility.
        """
        if not request.bars:
            raise RuntimeError("ANALYSIS_REQUIRES_CLOSED_BROKER_BARS")
        symbol = request.proposal.symbol
        timeframe = request.bars[-1].timeframe
        now_utc = datetime.now(timezone.utc)
        evidence_results = tuple(
            provider_gateway.collect_evidence(
                provider, symbol=symbol, timeframe=timeframe, bars=request.bars, now_utc=now_utc
            )
            for provider in evidence_providers
        )
        thresholds = self._regime_thresholds.get(f"{symbol}|{timeframe.value}")
        if thresholds is None:
            raise RuntimeError("MARKET_REGIME_CALIBRATION_UNAVAILABLE")
        active_regime = classify_market_regime(request.bars, thresholds).regime.value
        agent_evidence = tuple(
            replace(
                item,
                regime=active_regime,
                regime_fit=(
                    not item.agent_id.startswith("ollama-")
                    and school_regime_fit(item.school, active_regime)
                ),
            )
            for result in evidence_results
            if result.status is ProviderStatus.READY
            for item in result.items
        )
        if timeframe_bars is not None:
            timeframe_evidence = build_timeframe_evidence(
                dict(timeframe_bars), symbol=symbol, now_utc=now_utc
            )
        elif not timeframe_evidence:
            if self._bar_store is None or not self._bar_timeframes:
                raise RuntimeError("DURABLE_MULTI_TIMEFRAME_BAR_STORE_NOT_CONFIGURED")
            self.capture_once()
            context = self._last_decision_context
            if context is None:
                raise RuntimeError("BROKER_ACCOUNT_CONTEXT_UNAVAILABLE_FOR_MTF")
            _, _, broker_server, account_login, _ = context
            account_key = f"{broker_server}|{account_login}"
            stored_timeframe_bars = {
                configured_timeframe: self._bar_store.load(
                    account_key,
                    symbol,
                    configured_timeframe,
                    self._bar_history_start_utc,
                    now_utc,
                )
                for configured_timeframe in self._bar_timeframes
            }
            timeframe_evidence = build_timeframe_evidence(
                stored_timeframe_bars, symbol=symbol, now_utc=now_utc
            )
        provider_failures = tuple(
            f"AI_PROVIDER:{result.provider_id}:{reason}"
            for result in evidence_results
            if result.status is not ProviderStatus.READY
            for reason in result.reason_codes
        )
        effective_required_timeframes = required_timeframes or self._bar_timeframes
        available_timeframes = {item.timeframe for item in timeframe_evidence}
        if len(timeframe_evidence) < 2:
            provider_failures += ("MTF:INSUFFICIENT_CLOSED_TIMEFRAME_EVIDENCE",)
        if effective_required_timeframes and not set(effective_required_timeframes).issubset(
            available_timeframes
        ):
            provider_failures += ("MTF:REQUIRED_TIMEFRAME_EVIDENCE_MISSING",)
        event_result = provider_gateway.collect_events(
            event_provider, symbols=(symbol,), now_utc=now_utc
        )
        if event_result.status is not ProviderStatus.READY:
            provider_failures += tuple(
                f"EVENT_PROVIDER:{event_result.provider_id}:{reason}"
                for reason in event_result.reason_codes
            )
        return self.evaluate_analyzed_candidate(
            request,
            agent_evidence=agent_evidence,
            timeframe_evidence=timeframe_evidence,
            scheduled_events=event_result.items,
            event_feed_source=(
                event_result.provider_id if event_result.status is ProviderStatus.READY else None
            ),
            event_feed_source_qualified=event_result.status is ProviderStatus.READY,
            event_feed_fetched_at_utc=event_result.fetched_at_utc,
            required_schools=required_schools,
            required_timeframes=effective_required_timeframes,
            minimum_independent_groups=minimum_independent_groups,
            max_event_feed_age_seconds=max_event_feed_age_seconds,
            pre_event_blackout_seconds=pre_event_blackout_seconds,
            post_event_blackout_seconds=post_event_blackout_seconds,
            provider_failure_reasons=provider_failures,
        )

    def capture_once(self) -> dict[str, Any]:
        self.state = SystemState.CONNECTING
        try:
            self._broker.connect()
            if not self._broker.is_connected():
                raise RuntimeError("broker did not report a healthy connection")
            self.state = SystemState.SNAPSHOTTING
            account = self._broker.account_snapshot()
            positions = self._broker.positions()
            positions_observed_at = datetime.now(timezone.utc)
            orders = self._broker.orders()
            # Include every open-position and pending-order symbol, not only the watchlist.
            symbols_to_capture = tuple(
                dict.fromkeys(
                    (
                        *self._symbols,
                        *(position.symbol for position in positions),
                        *(order.symbol for order in orders),
                    )
                )
            )
            specs = {symbol: self._broker.symbol_spec(symbol) for symbol in symbols_to_capture}
            quotes = {symbol: self._broker.quote(symbol) for symbol in symbols_to_capture}

            intents = (
                self._execution_state_store.list_all()
                if self._execution_state_store is not None
                else ()
            )
            history_now = datetime.now(timezone.utc)
            history_start = self._history_start_utc or history_now.replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            if history_start >= history_now:
                raise ValueError("configured broker history start must precede the current time")
            history_errors: dict[str, str] = {}
            history_store_sync: dict[str, Any] | None = None
            refresh_history = (
                self._history_cache is None
                or self._history_cache_at is None
                or (history_now - self._history_cache_at).total_seconds()
                >= self._history_refresh_interval_seconds
            )
            if refresh_history:
                try:
                    historical_orders = self._broker.history_orders(history_start, history_now)
                except Exception as exc:
                    historical_orders = ()
                    history_errors["orders"] = type(exc).__name__
                try:
                    deals = self._broker.history_deals(history_start, history_now)
                except Exception as exc:
                    deals = ()
                    history_errors["deals"] = type(exc).__name__
                if not history_errors and self._history_store is not None:
                    try:
                        sync_result = self._history_store.sync(
                            account_key=f"{account.server}|{account.login}",
                            orders=historical_orders,
                            deals=deals,
                            observed_at_utc=datetime.now(timezone.utc),
                        )
                        history_store_sync = asdict(sync_result)
                    except BrokerHistoryConflict:
                        history_errors["store"] = "BrokerHistoryConflict"
                if not history_errors:
                    self._history_cache = (historical_orders, deals)
                    self._history_cache_at = history_now
                else:
                    self._history_cache = None
                    self._history_cache_at = None
            else:
                cached_history = self._history_cache
                if cached_history is None:
                    raise RuntimeError("broker history cache invariant violated")
                historical_orders, deals = cached_history
            history_end = self._history_cache_at or history_now
            history_freshness_now = datetime.now(timezone.utc)
            history_cache_age_seconds = (
                (history_freshness_now - self._history_cache_at).total_seconds()
                if self._history_cache_at is not None
                else None
            )
            # Full-history coverage and freshness are separate guarantees. A
            # previously complete history snapshot becomes unsafe for risk use
            # once it is older than one minute, even if the operator attested it.
            history_fresh = (
                history_cache_age_seconds is not None and 0 <= history_cache_age_seconds <= 60
            )

            unique_deal_tickets = len({deal.ticket for deal in deals}) == len(deals)
            unique_order_tickets = len({order.ticket for order in historical_orders}) == len(
                historical_orders
            )
            records_in_window = (
                all(position.time_utc >= history_start for position in positions)
                and all(order.time_setup_utc >= history_start for order in orders)
                and all(history_start <= deal.time_utc <= history_end for deal in deals)
                and all(
                    history_start <= order.setup_at_utc <= history_end
                    and (order.done_at_utc is None or order.done_at_utc <= history_end)
                    for order in historical_orders
                )
                and all(
                    intent.created_at_verified
                    and intent.created_at_utc is not None
                    and intent.created_at_utc >= history_start
                    for intent in intents
                )
            )
            history_coverage_complete = (
                self._history_coverage_confirmed
                and self._history_start_utc is not None
                and not history_errors
                and unique_deal_tickets
                and unique_order_tickets
                and records_in_window
            )
            history_complete = history_coverage_complete and history_fresh
            if (
                self._history_coverage_confirmed
                and not history_coverage_complete
                and not history_errors
            ):
                history_errors["coverage"] = (
                    "unverified_intent_or_duplicate_or_out_of_window_broker_history"
                )
            elif history_coverage_complete and not history_fresh:
                history_errors["freshness"] = "broker_history_stale"

            risk_day_state: dict[str, Any] | None = None
            risk_day_state_error: str | None = None
            if self._risk_day_state_store is not None:
                if not history_complete:
                    risk_day_state_error = (
                        "broker_history_stale"
                        if history_coverage_complete
                        else "complete_lifetime_history_not_verified"
                    )
                else:
                    cash_flow_types = {"2", "3", "5", "6"}
                    non_trading_cost_types = {"4", "7", "8", "9", "10", "11", "12"}
                    trading_types = {"0", "1"}
                    unclassified_nonzero = any(
                        deal.deal_type
                        not in (cash_flow_types | non_trading_cost_types | trading_types)
                        and (deal.profit + deal.commission + deal.swap + deal.fee) != 0
                        for deal in deals
                    )
                    if unclassified_nonzero:
                        risk_day_state_error = "unclassified_nonzero_broker_deal"
                    else:
                        cumulative_cash_flow = sum(
                            (
                                deal.profit + deal.commission + deal.swap + deal.fee
                                for deal in deals
                                if deal.deal_type in cash_flow_types
                            ),
                            Decimal("0"),
                        )
                        try:
                            state = self._risk_day_state_store.observe(
                                account_key=f"{account.server}|{account.login}",
                                currency=account.currency,
                                equity=account.equity,
                                cumulative_cash_flow=cumulative_cash_flow,
                                history_complete=True,
                                observed_at_utc=account.captured_at_utc,
                            )
                            risk_day_state = asdict(state)
                        except RiskDayStateUnavailable as exc:
                            risk_day_state_error = str(exc)

            captured_at = datetime.now(timezone.utc)
            market_data_quality_report = evaluate_market_data_quality(
                required_symbols=symbols_to_capture,
                quotes=quotes,
                symbol_specs=specs,
                now_utc=captured_at,
            )
            account_risk_state = None
            policy: RiskPolicy | None = None
            account_risk_state_error: str | None = None
            if self._policy_cache is None:
                account_risk_state_error = "POLICY_CACHE_NOT_CONFIGURED"
            else:
                try:
                    policy = cast(RiskPolicy, self._policy_cache.load(now_utc=captured_at))
                except PolicyCacheError as exc:
                    account_risk_state_error = f"POLICY_CACHE_UNAVAILABLE: {exc}"
                else:
                    market_data_quality_report = evaluate_market_data_quality(
                        required_symbols=symbols_to_capture,
                        quotes=quotes,
                        symbol_specs=specs,
                        now_utc=captured_at,
                        max_spread_points=policy.max_spread_points,
                    )
                    if not market_data_quality_report.is_usable:
                        account_risk_state = safe_hold_account_risk_state(
                            policy=policy,
                            account=account,
                            reason_codes=market_data_quality_report.reason_codes,
                            positions_count=len(positions),
                            now_utc=captured_at,
                        )
                        account_risk_state_error = ";".join(market_data_quality_report.reason_codes)
                    elif risk_day_state is None:
                        hold_reason = (
                            "BROKER_HISTORY_STALE"
                            if history_coverage_complete and not history_fresh
                            else "BROKER_HISTORY_INCOMPLETE"
                            if not history_coverage_complete
                            else "RISK_DAY_STATE_UNAVAILABLE"
                        )
                        account_risk_state = safe_hold_account_risk_state(
                            policy=policy,
                            account=account,
                            reason_codes=(hold_reason,),
                            positions_count=len(positions),
                            now_utc=captured_at,
                        )
                        if risk_day_state_error:
                            account_risk_state_error = risk_day_state_error
                    else:
                        cash_flow_types = {"2", "3", "5", "6"}
                        non_trading_cost_types = {"4", "7", "8", "9", "10", "11", "12"}
                        trading_types = {"0", "1"}
                        risk_deals = tuple(
                            RiskLedgerDeal(
                                idempotency_key=f"mt5:{deal.ticket}",
                                occurred_at_utc=deal.time_utc,
                                amount=deal.profit + deal.commission + deal.swap + deal.fee,
                                currency=account.currency,
                                category=(
                                    DealCategory.CASH_FLOW
                                    if deal.deal_type in cash_flow_types
                                    else DealCategory.NON_TRADING_COST
                                    if deal.deal_type in non_trading_cost_types
                                    else DealCategory.TRADING
                                    if deal.deal_type in trading_types
                                    else DealCategory.OTHER
                                ),
                            )
                            for deal in deals
                        )
                        account_risk_state = calculate_account_risk_state(
                            policy=policy,
                            account=account,
                            positions=positions,
                            pending_orders=orders,
                            symbol_specs=specs,
                            quotes=quotes,
                            deals=risk_deals,
                            day_start_utc=risk_day_state["day_start_utc"],
                            day_open_equity=risk_day_state["day_open_equity"],
                            cashflow_adjusted_high_watermark_equity=(
                                risk_day_state["cashflow_adjusted_high_watermark_equity"]
                            ),
                            history_complete=history_complete,
                            positions_complete=True,
                            positions_observed_at_utc=positions_observed_at,
                            now_utc=captured_at,
                            high_watermark_valid=bool(risk_day_state["high_watermark_valid"]),
                        )
                    if (
                        account_risk_state is not None
                        and account_risk_state.status is RiskLedgerStatus.SAFE_HOLD
                        and account_risk_state_error is None
                    ):
                        account_risk_state_error = ";".join(account_risk_state.reason_codes)

            if policy is not None and account_risk_state is not None:
                self._last_decision_context = (
                    policy,
                    account_risk_state,
                    account.server,
                    account.login,
                    captured_at,
                )
            else:
                self._last_decision_context = None

            previous_event = self._journal.latest_event("BROKER_READ_ONLY_SNAPSHOT")
            previous_positions = None
            if previous_event is not None:
                previous_positions = tuple(
                    _position_from_payload(item)
                    for item in previous_event.payload.get("positions", [])
                )
            position_reconciliation = reconcile_positions(previous_positions, positions)
            observations = observe_positions(positions, quotes)
            broker_reconciliation = reconcile_broker_state(
                account=account,
                positions=positions,
                active_orders=orders,
                historical_orders=historical_orders,
                deals=deals,
                intents=intents,
                history_complete=history_complete,
                positions_complete=True,
            )

            bar_history: dict[str, Any] = {}
            bar_history_errors: dict[str, str] = {}
            if self._bar_store is not None and self._bar_timeframes:
                account_key = f"{account.server}|{account.login}"
                for symbol in self._symbols:
                    for timeframe in self._bar_timeframes:
                        key = f"{symbol}:{timeframe.value}"
                        try:
                            latest = self._bar_store.latest_open_time(
                                account_key, symbol, timeframe
                            )
                            fetch_start = (
                                latest if latest is not None else self._bar_history_start_utc
                            )
                            if fetch_start < history_now:
                                bars = self._broker.history_bars(
                                    symbol, timeframe, fetch_start, history_now
                                )
                                sync = self._bar_store.sync(account_key, bars)
                            else:
                                sync = {"received": 0, "inserted": 0, "unchanged": 0}
                            stored = self._bar_store.load(
                                account_key,
                                symbol,
                                timeframe,
                                self._bar_history_start_utc,
                                history_now,
                            )
                            replay = replay_bars(stored)
                            gaps = tuple(frame.gap_before for frame in replay if frame.gap_before)
                            bar_quality = evaluate_bar_series_quality(
                                symbol=symbol,
                                bars=stored,
                                expected_open_times_utc=tuple(bar.open_time_utc for bar in stored),
                                now_utc=history_now,
                                max_latest_bar_age_seconds=max(timeframe.seconds * 2, 60),
                            )
                            analysis: dict[str, Any] = {}
                            if not bar_quality.is_usable:
                                quality_reasons = bar_quality.reason_codes
                                for component in ("price_action", "technical_indicators", "regime"):
                                    analysis[component] = {
                                        "status": "DATA_QUALITY_REJECTED",
                                        "reason_codes": quality_reasons,
                                    }
                            else:
                                try:
                                    analysis["price_action"] = {
                                        "status": "READY",
                                        "report": asdict(analyze_price_action(stored)),
                                    }
                                except ValueError as exc:
                                    analysis["price_action"] = {
                                        "status": "INSUFFICIENT_HISTORY",
                                        "reason": str(exc),
                                    }
                                try:
                                    analysis["technical_indicators"] = {
                                        "status": "READY",
                                        "report": asdict(calculate_technical_indicators(stored)),
                                    }
                                except ValueError as exc:
                                    analysis["technical_indicators"] = {
                                        "status": "INSUFFICIENT_HISTORY",
                                        "reason": str(exc),
                                    }
                                thresholds = self._regime_thresholds.get(key)
                                if thresholds is None:
                                    analysis["regime"] = {
                                        "status": "NOT_CONFIGURED",
                                        "reason": "PER_SYMBOL_TIMEFRAME_CALIBRATION_REQUIRED",
                                    }
                                else:
                                    try:
                                        analysis["regime"] = {
                                            "status": "READY",
                                            "report": asdict(
                                                classify_market_regime(stored, thresholds)
                                            ),
                                        }
                                    except ValueError as exc:
                                        analysis["regime"] = {
                                            "status": "INSUFFICIENT_HISTORY",
                                            "reason": str(exc),
                                        }
                            analysis_status = (
                                "INCOMPLETE"
                                if not bar_quality.is_usable
                                or any(
                                    item["status"] == "INSUFFICIENT_HISTORY"
                                    for item in analysis.values()
                                )
                                else "PARTIAL"
                                if analysis["regime"]["status"] == "NOT_CONFIGURED"
                                else "READY"
                            )
                            bar_history[key] = {
                                "status": "READY"
                                if bar_quality.is_usable
                                else ("NO_DATA" if not stored else "QUALITY_REJECTED"),
                                "quality": asdict(bar_quality),
                                "bar_count": len(stored),
                                "gap_count": len(gaps),
                                "unclassified_session_gaps": [
                                    {
                                        "previous_open_time_utc": gap.previous_open_time_utc.isoformat(),
                                        "next_open_time_utc": gap.next_open_time_utc.isoformat(),
                                        "missing_intervals": gap.missing_intervals,
                                    }
                                    for gap in gaps
                                ],
                                "last_bar_open_time_utc": (
                                    stored[-1].open_time_utc.isoformat() if stored else None
                                ),
                                "sync": sync,
                                "analysis_status": analysis_status,
                                "analysis": analysis,
                            }
                        except Exception as exc:
                            bar_history_errors[key] = type(exc).__name__
                            bar_history[key] = {"status": "INCOMPLETE", "bar_count": 0}
            bar_history_status = (
                "DISABLED"
                if not self._bar_timeframes
                else "INCOMPLETE"
                if bar_history_errors
                else "READY"
                if bar_history
                and all(item.get("bar_count", 0) > 0 for item in bar_history.values())
                else "INCOMPLETE"
                if any(item.get("bar_count", 0) > 0 for item in bar_history.values())
                else "NO_DATA"
            )

            snapshot = {
                "account": asdict(account),
                "symbols": {key: asdict(value) for key, value in specs.items()},
                "quotes": {key: asdict(value) for key, value in quotes.items()},
                "positions": [asdict(item) for item in positions],
                "orders": [asdict(item) for item in orders],
                "historical_orders": [asdict(item) for item in historical_orders],
                "deals": [asdict(item) for item in deals],
                "history_window_start_utc": history_start,
                "history_window_end_utc": history_end,
                "positions_observed_at_utc": positions_observed_at,
                "history_complete": history_complete,
                "history_coverage_complete": history_coverage_complete,
                "history_fresh": history_fresh,
                "history_cache_age_seconds": history_cache_age_seconds,
                "history_coverage": (
                    "OPERATOR_ATTESTED_FULL_HISTORY"
                    if history_complete
                    else "OPERATOR_ATTESTED_HISTORY_STALE"
                    if history_coverage_complete and not history_fresh
                    else "ATTESTATION_REJECTED"
                    if self._history_coverage_confirmed
                    else "CONFIGURED_RANGE_NOT_ATTESTED"
                    if self._history_start_utc
                    else "REQUESTED_UTC_DAY_ONLY_UNVERIFIED"
                ),
                "history_errors": history_errors,
                "history_store_sync": history_store_sync,
                "risk_day_state": risk_day_state,
                "risk_day_state_error": risk_day_state_error,
                "market_data_quality": asdict(market_data_quality_report),
                "bar_history": bar_history,
                "bar_history_errors": bar_history_errors,
                "bar_history_status": bar_history_status,
                "market_analysis": {
                    key: value.get("analysis", {}) for key, value in bar_history.items()
                },
                "market_data_quality_status": market_data_quality_report.status.value,
                "account_risk_state": (
                    asdict(account_risk_state) if account_risk_state is not None else None
                ),
                "account_risk_state_status": (
                    account_risk_state.status.value
                    if account_risk_state is not None
                    else "SAFE_HOLD"
                ),
                "account_risk_state_error": account_risk_state_error,
                "positions_complete": True,
                "account_kind": "UNKNOWN",
                "position_observations": [asdict(item) for item in observations],
                "reconciliation": asdict(position_reconciliation),
                "broker_reconciliation": asdict(broker_reconciliation),
                "captured_at_utc": captured_at,
            }
            journal_payload = cast(dict[str, Any], _json_value(snapshot))
            journal_payload["account"]["login"] = f"***{str(account.login)[-4:]}"
            self._journal.append("BROKER_READ_ONLY_SNAPSHOT", journal_payload)
            self._journal.append(
                "POSITION_RECONCILIATION",
                cast(dict[str, Any], _json_value(asdict(position_reconciliation))),
            )
            self._journal.append(
                "BROKER_RECONCILIATION",
                cast(dict[str, Any], _json_value(asdict(broker_reconciliation))),
            )
            self._journal.append(
                "POSITION_OBSERVATIONS",
                {"observations": _json_value([asdict(item) for item in observations])},
            )
            if self._bar_timeframes:
                self._journal.append(
                    "MARKET_ANALYSIS",
                    {
                        "status": bar_history_status,
                        "analysis": _json_value(
                            {key: value.get("analysis", {}) for key, value in bar_history.items()}
                        ),
                    },
                )
                self._journal.append(
                    "OHLC_HISTORY_SYNC",
                    {
                        "status": bar_history_status,
                        "series": _json_value(bar_history),
                        "errors": bar_history_errors,
                    },
                )
            self._journal.append(
                "MARKET_DATA_QUALITY",
                cast(dict[str, Any], _json_value(asdict(market_data_quality_report))),
            )
            self._journal.append(
                "ACCOUNT_RISK_STATE",
                {
                    "state": (
                        _json_value(asdict(account_risk_state))
                        if account_risk_state is not None
                        else None
                    ),
                    "status": (
                        account_risk_state.status.value
                        if account_risk_state is not None
                        else "SAFE_HOLD"
                    ),
                    "error": account_risk_state_error,
                },
            )
            self._journal.append(
                "BROKER_HISTORY_SYNC_STATUS",
                {
                    "coverage": snapshot["history_coverage"],
                    "history_complete": history_complete,
                    "errors": history_errors,
                    "window_start_utc": history_start.isoformat(),
                    "window_end_utc": history_end.isoformat(),
                },
            )
            if self._risk_day_state_store is not None:
                self._journal.append(
                    "RISK_DAY_STATE",
                    {
                        "state": _json_value(risk_day_state) if risk_day_state else None,
                        "error": risk_day_state_error,
                        "high_watermark_valid": (
                            bool(risk_day_state["high_watermark_valid"])
                            if risk_day_state
                            else False
                        ),
                    },
                )
            self._journal.append(
                "AGENT_STATE_CHANGED",
                {"state": SystemState.READY_READ_ONLY.value, "mode": "READ_ONLY"},
            )
            self.state = SystemState.READY_READ_ONLY
            return cast(dict[str, Any], _json_value(snapshot))
        except Exception as exc:
            self.state = SystemState.SAFE_HOLD
            try:
                self._journal.append(
                    "AGENT_SAFE_HOLD", {"reason": type(exc).__name__, "message": str(exc)[:500]}
                )
            except Exception:
                pass
            raise
        finally:
            self._broker.close()
