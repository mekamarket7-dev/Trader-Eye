import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

import pytest

from trader_eye_agent.runtime import ReadOnlyAgentRuntime
from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.models import AccountSnapshot, QuoteSnapshot, SymbolSpec
from trader_eye_persistence.decision_trace_store import SQLiteDecisionTraceStore
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal
from trader_eye_risk.decision_pipeline import TradeDecisionRequest


class ReadOnlyFakeBroker:
    """Minimal broker double for verifying runtime decision safety boundaries."""

    def __init__(self):
        self.closed = False

    def connect(self):
        self.closed = False

    def is_connected(self):
        return True

    def account_snapshot(self):
        now = datetime.now(timezone.utc)
        return AccountSnapshot(
            123,
            "Demo",
            "USD",
            Decimal("1000"),
            Decimal("1000"),
            Decimal("0"),
            Decimal("1000"),
            100,
            now,
        )

    def positions(self):
        return ()

    def orders(self):
        return ()

    def history_orders(self, start_utc, end_utc):
        return ()

    def history_deals(self, start_utc, end_utc):
        return ()

    def symbol_spec(self, symbol):
        return SymbolSpec(
            symbol,
            5,
            Decimal("0.00001"),
            Decimal("0.00001"),
            Decimal("1"),
            Decimal("100000"),
            Decimal("0.01"),
            Decimal("100"),
            Decimal("0.01"),
            1,
            datetime.now(timezone.utc),
        )

    def quote(self, symbol):
        now = datetime.now(timezone.utc)
        return QuoteSnapshot(
            symbol, Decimal("1.10000"), Decimal("1.10020"), int(now.timestamp() * 1000), now
        )

    def close(self):
        self.closed = True


def test_runtime_refuses_candidate_without_signed_account_risk_context(tmp_path):
    broker = ReadOnlyFakeBroker()
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        trace_store = SQLiteDecisionTraceStore(tmp_path / "decision-traces.sqlite3")
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",), decision_trace_store=trace_store)
        with pytest.raises(RuntimeError, match="SIGNED_POLICY_OR_ACCOUNT_RISK_CONTEXT_UNAVAILABLE"):
            runtime.evaluate_trade_candidate(cast(TradeDecisionRequest, None))
        assert broker.closed
        assert trace_store.count() == 0


def test_runtime_rejects_tampered_decision_trace_store_before_capture(tmp_path):
    broker = ReadOnlyFakeBroker()
    database_path = tmp_path / "decision-traces.sqlite3"
    trace_store = SQLiteDecisionTraceStore(database_path)
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        runtime = ReadOnlyAgentRuntime(broker, journal, ("EURUSD",), decision_trace_store=trace_store)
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
        assert not broker.closed



def test_analysis_orchestrator_requires_local_regime_calibration_before_broker_access(tmp_path):
    broker = ReadOnlyFakeBroker()
    now = datetime.now(timezone.utc)
    bar = OHLCBar(
        symbol="EURUSD",
        timeframe=BarTimeframe.M5,
        open_time_utc=now - timedelta(minutes=5),
        open=Decimal("1.1000"),
        high=Decimal("1.1010"),
        low=Decimal("1.0990"),
        close=Decimal("1.1005"),
        tick_volume=100,
        spread_points=10,
        real_volume=0,
        captured_at_utc=now,
    )
    request = cast(
        TradeDecisionRequest,
        SimpleNamespace(
            bars=(bar,),
            proposal=SimpleNamespace(symbol="EURUSD"),
        ),
    )
    with SQLiteEventJournal(tmp_path / "journal.sqlite3") as journal:
        trace_store = SQLiteDecisionTraceStore(tmp_path / "decision-traces.sqlite3")
        runtime = ReadOnlyAgentRuntime(
            broker,
            journal,
            ("EURUSD",),
            decision_trace_store=trace_store,
        )
        with pytest.raises(RuntimeError, match="MARKET_REGIME_CALIBRATION_UNAVAILABLE"):
            runtime.evaluate_analyzed_candidate(
                request,
                agent_evidence=(),
                timeframe_evidence=(),
                scheduled_events=(),
                event_feed_source=None,
                event_feed_source_qualified=False,
                event_feed_fetched_at_utc=None,
            )
        assert not broker.closed
        assert trace_store.count() == 0
