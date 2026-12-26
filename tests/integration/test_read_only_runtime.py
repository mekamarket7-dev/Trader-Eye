from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from decimal import Decimal
import sqlite3
from typing import cast

from trader_eye_agent.local_state.policy_cache import LocalPolicyCache
from trader_eye_agent.runtime import ReadOnlyAgentRuntime
from trader_eye_domain.history import DealSnapshot, HistoricalOrderSnapshot
from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.models import (
    AccountSnapshot,
    OrderSnapshot,
    PositionSnapshot,
    QuoteSnapshot,
    SymbolSpec,
    SystemState,
)
from trader_eye_persistence.bar_store import SQLiteOHLCBarStore
from trader_eye_persistence.decision_trace_store import SQLiteDecisionTraceStore
from trader_eye_persistence.history_store import SQLiteBrokerHistoryStore
from trader_eye_persistence.risk_day_state import SQLiteRiskDayStateStore
from trader_eye_persistence.sqlite_journal import JournalIntegrityError, SQLiteEventJournal
from trader_eye_reconciliation.execution_state import ExecutionStateStore
from trader_eye_risk.ledger import RiskLedgerStatus
from trader_eye_risk.policy import RiskPolicy, sign_policy
from trader_eye_risk.decision_pipeline import TradeDecisionRequest


class FakeBroker:
    def __init__(self) -> None:
        self.closed = False
        self.spec_symbols = []
        self.quote_symbols = []
        self.fail_deal_history = False
        self.current_orders = ()
        self.historical_orders = ()
        self.historical_deals = ()
        self.history_windows = []
        self.bar_history_calls = []
        self.account_time = None
        self.current_positions = (
            PositionSnapshot(
                10, "EURUSD", "BUY", Decimal("0.1"), Decimal("1.1"), Decimal("1.09"),
                Decimal("1.12"), Decimal("2"), datetime.now(timezone.utc)
            ),
        )

    def connect(self) -> None:
        return None

    def is_connected(self) -> bool:
        return True

    def account_snapshot(self):
        return AccountSnapshot(
            123, "Demo", "USD", Decimal("1000"), Decimal("1000"), Decimal("0"),
            Decimal("1000"), 100, self.account_time or datetime.now(timezone.utc)
        )

    def symbol_spec(self, symbol):
        self.spec_symbols.append(symbol)
        return SymbolSpec(
            symbol, 5, Decimal("0.00001"), Decimal("0.00001"), Decimal("1"),
            Decimal("100000"), Decimal("0.01"), Decimal("100"), Decimal("0.01"),
            1, datetime.now(timezone.utc)
        )

    def quote(self, symbol):
        self.quote_symbols.append(symbol)
        return QuoteSnapshot(
            symbol, Decimal("1.1"), Decimal("1.1002"),
            int(datetime.now(timezone.utc).timestamp() * 1000), datetime.now(timezone.utc)
        )

    def positions(self):
        return self.current_positions

    def orders(self):
        return self.current_orders

    def history_orders(self, start_utc, end_utc):
        self.history_windows.append((start_utc, end_utc, "orders"))
        return self.historical_orders

    def history_deals(self, start_utc, end_utc):
        self.history_windows.append((start_utc, end_utc, "deals"))
        if self.fail_deal_history:
            raise RuntimeError("history unavailable")
        return self.historical_deals

    def history_bars(self, symbol, timeframe, start_utc, end_utc):
        self.bar_history_calls.append((symbol, timeframe, start_utc, end_utc))
        opened = end_utc.replace(second=0, microsecond=0) - timedelta(minutes=10)
        opened = opened.replace(minute=(opened.minute // 5) * 5)
        captured = datetime.now(timezone.utc)
        return (
            OHLCBar(
                symbol, timeframe, opened, Decimal("1.1"), Decimal("1.11"),
                Decimal("1.09"), Decimal("1.105"), 100, 10, 0, captured,
            ),
        )

    def close(self) -> None:
        self.closed = True


def test_runtime_captures_read_only_snapshot_and_closes_broker(tmp_path) -> None:
    broker = FakeBroker()
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        snapshot = runtime.capture_once()
        assert runtime.state is SystemState.READY_READ_ONLY
        assert len(snapshot["positions"]) == 1
        assert snapshot["reconciliation"]["baseline_available"] is False
        assert snapshot["history_complete"] is False
        assert snapshot["positions_complete"] is True
        assert snapshot["market_data_quality_status"] == "READY"
        assert snapshot["market_data_quality"]["checked_symbols"] == ["EURUSD"]
        assert snapshot["broker_reconciliation"]["status"] == "SAFE_HOLD"
        assert snapshot["deals"] == []
        assert broker.closed
        assert journal.verify_integrity() == 8


def test_runtime_reconciles_successive_snapshots_from_durable_journal(tmp_path) -> None:
    broker = FakeBroker()
    path = tmp_path / "journal.sqlite3"
    with SQLiteEventJournal(path) as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        first = runtime.capture_once()
        assert first["reconciliation"]["baseline_available"] is False

    broker.closed = False
    broker.current_positions = ()
    with SQLiteEventJournal(path) as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        second = runtime.capture_once()
        assert second["reconciliation"]["baseline_available"] is True
        assert second["reconciliation"]["changes"][0]["code"] == "CLOSED_OR_NO_LONGER_OBSERVED"
        assert journal.verify_integrity() == 16


def test_runtime_adds_all_open_position_symbols_to_quote_and_spec_capture(tmp_path) -> None:
    broker = FakeBroker()
    broker.current_positions = (
        PositionSnapshot(
            22, "XAUUSD", "SELL", Decimal("0.1"), Decimal("2000"), Decimal("2010"),
            Decimal("1980"), Decimal("1"), datetime.now(timezone.utc)
        ),
    )
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        snapshot = runtime.capture_once()
        assert set(snapshot["symbols"]) == {"EURUSD", "XAUUSD"}
        assert set(snapshot["quotes"]) == {"EURUSD", "XAUUSD"}
        assert "XAUUSD" in broker.spec_symbols
        assert "XAUUSD" in broker.quote_symbols


def test_history_api_failure_does_not_discard_valid_current_positions(tmp_path) -> None:
    broker = FakeBroker()
    broker.fail_deal_history = True
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        snapshot = runtime.capture_once()
        assert len(snapshot["positions"]) == 1
        assert snapshot["positions_complete"] is True
        assert snapshot["history_complete"] is False
        assert snapshot["history_errors"]["deals"] == "RuntimeError"


def test_runtime_adds_pending_order_symbols_to_quote_and_spec_capture(tmp_path) -> None:
    broker = FakeBroker()
    broker.current_positions = ()
    broker.current_orders = (
        OrderSnapshot(
            77, "XAGUSD", "BUY_LIMIT", Decimal("0.1"), Decimal("0.1"),
            Decimal("30"), Decimal("29"), Decimal("31"), datetime.now(timezone.utc)
        ),
    )
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        snapshot = runtime.capture_once()
        assert set(snapshot["symbols"]) == {"EURUSD", "XAGUSD"}
        assert set(snapshot["quotes"]) == {"EURUSD", "XAGUSD"}
        assert "XAGUSD" in broker.spec_symbols
        assert "XAGUSD" in broker.quote_symbols



def test_operator_attested_full_history_uses_configured_start_and_risk_day_store(tmp_path):
    broker = FakeBroker()
    broker.account_time = datetime.now(timezone.utc).replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    history_start = broker.account_time - timedelta(days=2)
    with (
        SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal,
        SQLiteRiskDayStateStore(tmp_path / "risk-day.sqlite3") as risk_store,
    ):
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",),
            risk_day_state_store=risk_store,
            history_start_utc=history_start,
            history_coverage_confirmed=True,
        )
        snapshot = runtime.capture_once()
        assert snapshot["history_complete"] is True
        assert snapshot["history_coverage"] == "OPERATOR_ATTESTED_FULL_HISTORY"
        assert all(window[0] == history_start for window in broker.history_windows)
        assert snapshot["risk_day_state"] is None
        assert "initial risk-day anchor" in snapshot["risk_day_state_error"]


def test_full_history_attestation_is_revoked_when_broker_history_call_fails(tmp_path):
    broker = FakeBroker()
    broker.fail_deal_history = True
    history_start = datetime.now(timezone.utc) - timedelta(days=2)
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",),
            history_start_utc=history_start,
            history_coverage_confirmed=True,
        )
        snapshot = runtime.capture_once()
        assert snapshot["history_complete"] is False
        assert snapshot["history_errors"]["deals"] == "RuntimeError"


def test_open_position_older_than_operator_attested_history_start_blocks_completeness(tmp_path):
    broker = FakeBroker()
    start = datetime.now(timezone.utc) - timedelta(hours=1)
    broker.current_positions = (
        PositionSnapshot(
            10, "EURUSD", "BUY", Decimal("0.1"), Decimal("1.1"), Decimal("1.09"),
            Decimal("1.12"), Decimal("2"), start - timedelta(days=1)
        ),
    )
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",),
            history_start_utc=start,
            history_coverage_confirmed=True,
        )
        snapshot = runtime.capture_once()
        assert snapshot["history_complete"] is False
        assert snapshot["history_errors"]["coverage"] == (
            "unverified_intent_or_duplicate_or_out_of_window_broker_history"
        )


def test_runtime_reuses_recent_history_snapshot_instead_of_refetching_each_cycle(tmp_path):
    broker = FakeBroker()
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",), history_refresh_interval_seconds=60
        )
        runtime.capture_once()
        runtime.capture_once()
        assert len(broker.history_windows) == 2


def test_runtime_without_signed_policy_cache_reports_safe_hold(tmp_path):
    broker = FakeBroker()
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        snapshot = runtime.capture_once()
        assert snapshot["account_risk_state"] is None
        assert snapshot["account_risk_state_status"] == "SAFE_HOLD"
        assert snapshot["account_risk_state_error"] == "POLICY_CACHE_NOT_CONFIGURED"


def test_runtime_binds_account_ledger_to_signed_policy_and_holds_without_day_anchor(tmp_path):
    now = datetime.now(timezone.utc)
    policy = RiskPolicy(
        policy_id="runtime-demo", version=1, account_login=123, broker_server="Demo",
        issued_at_utc=now - timedelta(minutes=1), expires_at_utc=now + timedelta(hours=1),
        allowed_symbols=("EURUSD",), risk_per_trade_fraction=Decimal("0.01"),
        max_daily_loss_fraction=Decimal("0.03"), max_drawdown_fraction=Decimal("0.10"),
        max_spread_points=Decimal("30"), max_margin_utilization_fraction=Decimal("0.50"),
        max_total_open_risk_fraction=Decimal("0.02"),
        max_symbol_open_risk_fraction=Decimal("0.015"),
        max_open_positions=3, kill_switch=False,
    )
    private_key = bytes(range(32))
    public_key = Ed25519PrivateKey.from_private_bytes(private_key).public_key().public_bytes(
        Encoding.Raw, PublicFormat.Raw
    )
    policy_cache = LocalPolicyCache(tmp_path / "risk-policy.json", public_key)
    policy_cache.install(sign_policy(policy, private_key), now_utc=now)

    broker = FakeBroker()
    broker.account_time = now.replace(hour=12, minute=0, second=0, microsecond=0)
    history_start = now - timedelta(days=2)
    with (
        SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal,
        SQLiteRiskDayStateStore(tmp_path / "risk-day.sqlite3") as risk_store,
    ):
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",),
            risk_day_state_store=risk_store,
            policy_cache=policy_cache,
            history_start_utc=history_start,
            history_coverage_confirmed=True,
        )
        snapshot = runtime.capture_once()

    state = snapshot["account_risk_state"]
    assert snapshot["history_complete"] is True
    assert state["policy_id"] == "runtime-demo"
    assert state["policy_version"] == 1
    assert state["status"] == RiskLedgerStatus.SAFE_HOLD.value
    assert snapshot["market_data_quality_status"] == "READY"
    assert "RISK_DAY_STATE_UNAVAILABLE" in state["reason_codes"]
    assert state["new_trade_risk_budget"] == "0"


def test_unverified_or_pre_window_execution_intent_blocks_full_history_coverage(tmp_path):
    broker = FakeBroker()
    now = datetime.now(timezone.utc)
    history_start = now - timedelta(days=1)
    with (
        SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal,
        ExecutionStateStore(tmp_path / "execution.sqlite3") as execution_store,
    ):
        execution_store.prepare("legacy-intent", {"symbol": "EURUSD"})
        execution_store._db.execute(
            "UPDATE execution_intents SET created_at_utc=?, created_at_verified=0 "
            "WHERE idempotency_key=?",
            ((now - timedelta(days=2)).isoformat(), "legacy-intent"),
        )
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",), execution_store,
            history_start_utc=history_start,
            history_coverage_confirmed=True,
        )
        snapshot = runtime.capture_once()
        assert snapshot["history_complete"] is False
        assert snapshot["history_errors"]["coverage"] == (
            "unverified_intent_or_duplicate_or_out_of_window_broker_history"
        )



def test_runtime_verifies_journal_once_at_startup_not_on_every_capture(tmp_path, monkeypatch):
    broker = FakeBroker()
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        original = journal.verify_integrity
        calls = 0

        def counted_verify():
            nonlocal calls
            calls += 1
            return original()

        monkeypatch.setattr(journal, "verify_integrity", counted_verify)
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))
        assert calls == 1
        runtime.capture_once()
        runtime.capture_once()
        assert calls == 1


def test_runtime_refuses_to_start_when_local_journal_hash_chain_is_tampered(tmp_path):
    broker = FakeBroker()
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        journal.append("TEST_EVENT", {"value": "original"})
        journal._connection.execute(
            "UPDATE journal_events SET payload_json=? WHERE sequence=1",
            ('{"value":"tampered"}',),
        )
        with pytest.raises(JournalIntegrityError, match="event hash mismatch"):
            ReadOnlyAgentRuntime(broker, journal, ("EURUSD",))



def test_stale_cached_full_history_forces_safe_hold_until_refresh(tmp_path):
    broker = FakeBroker()
    history_start = datetime.now(timezone.utc) - timedelta(days=2)
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(
            broker,
            journal,
            ("EURUSD",),
            history_start_utc=history_start,
            history_coverage_confirmed=True,
            history_refresh_interval_seconds=120,
        )
        first = runtime.capture_once()
        assert first["history_complete"] is True
        assert first["history_fresh"] is True

        runtime._history_cache_at = datetime.now(timezone.utc) - timedelta(seconds=61)
        stale = runtime.capture_once()

        assert stale["history_coverage_complete"] is True
        assert stale["history_fresh"] is False
        assert stale["history_complete"] is False
        assert stale["history_coverage"] == "OPERATOR_ATTESTED_HISTORY_STALE"
        assert stale["history_errors"]["freshness"] == "broker_history_stale"
        assert stale["broker_reconciliation"]["status"] == "SAFE_HOLD"



def test_runtime_persists_broker_history_and_order_tag_metadata_durably(tmp_path):
    broker = FakeBroker()
    now = datetime.now(timezone.utc)
    broker.historical_orders = (
        HistoricalOrderSnapshot(
            ticket=501, position_id=700, symbol="EURUSD", order_type="0", state="4",
            volume_initial=Decimal("0.1"), volume_current=Decimal("0"),
            price_open=Decimal("1.1"), price_current=Decimal("1.1"),
            stop_loss=Decimal("1.09"), take_profit=Decimal("1.12"),
            setup_at_utc=now - timedelta(minutes=2), done_at_utc=now - timedelta(minutes=1),
            setup_time_msc=int((now - timedelta(minutes=2)).timestamp() * 1000),
            done_time_msc=int((now - timedelta(minutes=1)).timestamp() * 1000),
            magic=12345, comment="TE1-aabbccddeeff001122334455",
        ),
    )
    broker.historical_deals = (
        DealSnapshot(
            ticket=601, order_ticket=501, position_id=700, symbol="EURUSD",
            deal_type="0", entry_type="0", volume=Decimal("0.1"), price=Decimal("1.1"),
            commission=Decimal("-0.1"), swap=Decimal("0"), profit=Decimal("0"),
            fee=Decimal("0"), time_utc=now - timedelta(minutes=1),
            time_msc=int((now - timedelta(minutes=1)).timestamp() * 1000),
            magic=12345, reason=0,
        ),
    )
    history_start = now - timedelta(days=2)
    with (
        SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal,
        SQLiteBrokerHistoryStore(tmp_path / "broker-history.sqlite3") as history_store,
    ):
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",),
            history_store=history_store,
            history_start_utc=history_start,
            history_coverage_confirmed=True,
        )
        snapshot = runtime.capture_once()
        assert snapshot["history_complete"] is True
        assert snapshot["history_store_sync"]["orders_inserted"] == 1
        assert snapshot["history_store_sync"]["deals_inserted"] == 1
        stored_order = history_store.orders("Demo|123")[0]
        assert stored_order["magic"] == 12345
        assert stored_order["comment"] == "TE1-aabbccddeeff001122334455"
        assert history_store.deals("Demo|123")[0]["ticket"] == 601


def test_runtime_fails_closed_on_immutable_history_store_conflict(tmp_path):
    broker = FakeBroker()
    now = datetime.now(timezone.utc)
    original_deal = DealSnapshot(
        ticket=602, order_ticket=501, position_id=700, symbol="EURUSD",
        deal_type="0", entry_type="0", volume=Decimal("0.1"), price=Decimal("1.1"),
        commission=Decimal("-0.1"), swap=Decimal("0"), profit=Decimal("0"),
        fee=Decimal("0"), time_utc=now - timedelta(minutes=1),
        time_msc=int((now - timedelta(minutes=1)).timestamp() * 1000),
        magic=12345, reason=0,
    )
    broker.historical_deals = (original_deal,)
    history_start = now - timedelta(days=2)
    with (
        SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal,
        SQLiteBrokerHistoryStore(tmp_path / "broker-history.sqlite3") as history_store,
    ):
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",),
            history_store=history_store,
            history_start_utc=history_start,
            history_coverage_confirmed=True,
            history_refresh_interval_seconds=1,
        )
        first = runtime.capture_once()
        assert first["history_complete"] is True
        broker.historical_deals = (replace(original_deal, profit=Decimal("99")),)
        runtime._history_cache_at = datetime.now(timezone.utc) - timedelta(seconds=2)
        second = runtime.capture_once()
        assert second["history_complete"] is False
        assert second["history_errors"]["store"] == "BrokerHistoryConflict"
        assert second["account_risk_state_status"] == "SAFE_HOLD"


def test_runtime_rejects_policy_excessive_spread_before_risk_state_can_be_ready(tmp_path):
    now = datetime.now(timezone.utc)
    policy = RiskPolicy(
        policy_id="spread-gate", version=1, account_login=123, broker_server="Demo",
        issued_at_utc=now - timedelta(minutes=1), expires_at_utc=now + timedelta(hours=1),
        allowed_symbols=("EURUSD",), risk_per_trade_fraction=Decimal("0.01"),
        max_daily_loss_fraction=Decimal("0.03"), max_drawdown_fraction=Decimal("0.10"),
        max_spread_points=Decimal("30"), max_margin_utilization_fraction=Decimal("0.50"),
        max_total_open_risk_fraction=Decimal("0.02"),
        max_symbol_open_risk_fraction=Decimal("0.015"),
        max_open_positions=3, kill_switch=False,
    )
    private_key = bytes(range(32))
    public_key = Ed25519PrivateKey.from_private_bytes(private_key).public_key().public_bytes(
        Encoding.Raw, PublicFormat.Raw
    )
    policy_cache = LocalPolicyCache(tmp_path / "risk-policy.json", public_key)
    policy_cache.install(sign_policy(policy, private_key), now_utc=now)

    broker = FakeBroker()

    def excessive_spread_quote(symbol):
        captured = datetime.now(timezone.utc)
        return QuoteSnapshot(
            symbol, Decimal("1.10000"), Decimal("1.10040"),
            int(captured.timestamp() * 1000), captured,
        )

    broker.quote = excessive_spread_quote
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",), policy_cache=policy_cache
        )
        snapshot = runtime.capture_once()

    assert snapshot["market_data_quality_status"] == "REJECTED"
    assert "EURUSD:SPREAD_LIMIT_EXCEEDED" in (
        snapshot["market_data_quality"]["reason_codes"]
    )
    assert snapshot["account_risk_state_status"] == RiskLedgerStatus.SAFE_HOLD.value
    assert "EURUSD:SPREAD_LIMIT_EXCEEDED" in (
        snapshot["account_risk_state"]["reason_codes"]
    )



def test_runtime_blocks_analysis_when_latest_closed_bar_is_stale(tmp_path):
    class StaleBarBroker(FakeBroker):
        def history_bars(self, symbol, timeframe, start_utc, end_utc):
            self.bar_history_calls.append((symbol, timeframe, start_utc, end_utc))
            opened = end_utc - timedelta(hours=2)
            captured = datetime.now(timezone.utc)
            return (
                OHLCBar(
                    symbol, timeframe, opened, Decimal("1.1"), Decimal("1.11"),
                    Decimal("1.09"), Decimal("1.105"), 100, 10, 0, captured,
                ),
            )

    broker = StaleBarBroker()
    start = datetime.now(timezone.utc) - timedelta(days=1)
    with (
        SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal,
        SQLiteOHLCBarStore(tmp_path / "bars.sqlite3") as bar_store,
    ):
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",), bar_store=bar_store,
            bar_timeframes=(BarTimeframe.M5,), bar_history_start_utc=start,
        )
        snapshot = runtime.capture_once()

    series = snapshot["bar_history"]["EURUSD:M5"]
    assert series["status"] == "QUALITY_REJECTED"
    assert series["quality"]["is_usable"] is False
    assert "LATEST_BAR_STALE" in series["quality"]["reason_codes"]
    assert snapshot["market_analysis"]["EURUSD:M5"]["technical_indicators"]["status"] == (
        "DATA_QUALITY_REJECTED"
    )


def test_runtime_ingests_and_replays_broker_ohlc_into_durable_store(tmp_path):
    broker = FakeBroker()
    start = datetime.now(timezone.utc) - timedelta(days=1)
    with (
        SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal,
        SQLiteOHLCBarStore(tmp_path / "bars.sqlite3") as bar_store,
    ):
        runtime = ReadOnlyAgentRuntime(
            broker, journal, ("EURUSD",), bar_store=bar_store,
            bar_timeframes=(BarTimeframe.M5,), bar_history_start_utc=start,
        )
        snapshot = runtime.capture_once()
        assert snapshot["bar_history_status"] == "READY"
        assert snapshot["bar_history"]["EURUSD:M5"]["bar_count"] == 1
        assert snapshot["market_analysis"]["EURUSD:M5"]["regime"]["status"] == "NOT_CONFIGURED"
        assert snapshot["market_analysis"]["EURUSD:M5"]["technical_indicators"]["status"] == "INSUFFICIENT_HISTORY"
        assert snapshot["market_analysis"]["EURUSD:M5"]["price_action"]["status"] == "INSUFFICIENT_HISTORY"
        assert broker.bar_history_calls[0][0:2] == ("EURUSD", BarTimeframe.M5)
        loaded = bar_store.load(
            "Demo|123", "EURUSD", BarTimeframe.M5, start, datetime.now(timezone.utc)
        )
        assert len(loaded) == 1
        assert journal.verify_integrity() >= 9



def test_runtime_refuses_decision_without_signed_account_risk_context(tmp_path):
    broker = FakeBroker()
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        trace_store = SQLiteDecisionTraceStore(tmp_path / "decision-traces.sqlite3")
        runtime = ReadOnlyAgentRuntime(
            broker,
            journal,
            ("EURUSD",),
            decision_trace_store=trace_store,
        )
        with pytest.raises(
            RuntimeError, match="SIGNED_POLICY_OR_ACCOUNT_RISK_CONTEXT_UNAVAILABLE"
        ):
            runtime.evaluate_trade_candidate(cast(TradeDecisionRequest, None))
        assert broker.closed
        assert trace_store.count() == 0



def test_runtime_rejects_tampered_decision_trace_store_before_candidate_evaluation(tmp_path):
    broker = FakeBroker()
    database_path = tmp_path / "decision-traces.sqlite3"
    trace_store = SQLiteDecisionTraceStore(database_path)
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(
            broker,
            journal,
            ("EURUSD",),
            decision_trace_store=trace_store,
        )
        with sqlite3.connect(database_path) as connection:
            connection.execute(
                """
                INSERT INTO decision_traces (
                    account_login, decision_id, payload_json, trace_hash,
                    previous_chain_hash, chain_hash
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (123, "a" * 64, "{}", "b" * 64, "0" * 64, "c" * 64),
            )
        with pytest.raises(RuntimeError, match="DECISION_TRACE_STORE_INTEGRITY_FAILURE"):
            runtime.evaluate_trade_candidate(cast(TradeDecisionRequest, None))
