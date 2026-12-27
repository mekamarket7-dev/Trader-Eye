import hashlib
import json
import sqlite3
from datetime import datetime, timezone

import pytest

from trader_eye_persistence.decision_trace_store import SQLiteDecisionTraceStore
from trader_eye_risk.decision_pipeline import DecisionTrace, TradeDecisionOutcome


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


def trace(reason: str = "NO_SETUP") -> DecisionTrace:
    payload = {
        "input_fingerprint": "a" * 64,
        "outcome": TradeDecisionOutcome.WAIT.value,
        "reason_codes": (reason,),
        "gate_results": (("analysis", "WAIT"),),
        "decided_at_utc": NOW,
        "policy_id": "policy-test",
        "policy_version": 1,
        "code_version": "test-v1",
        "model_versions": (),
        "market_data_quality_json": None,
        "bar_series_quality_json": None,
        "risk_cost_evidence_json": None,
        "analysis_evidence_json": '{"scenario":{},"multi_timeframe":{},"event_risk":{}}',
    }
    canonical = {
        "input_fingerprint": payload["input_fingerprint"],
        "outcome": payload["outcome"],
        "reason_codes": list(payload["reason_codes"]),
        "gate_results": [list(item) for item in payload["gate_results"]],
        "decided_at_utc": NOW.isoformat(),
        "policy_id": payload["policy_id"],
        "policy_version": 1,
        "code_version": "test-v1",
        "model_versions": [],
        "market_data_quality_json": None,
        "bar_series_quality_json": None,
        "risk_cost_evidence_json": None,
        "analysis_evidence_json": payload["analysis_evidence_json"],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return DecisionTrace(
        decision_id=digest,
        input_fingerprint="a" * 64,
        outcome=TradeDecisionOutcome.WAIT,
        reason_codes=(reason,),
        gate_results=(("analysis", "WAIT"),),
        decided_at_utc=NOW,
        policy_id="policy-test",
        policy_version=1,
        code_version="test-v1",
        model_versions=(),
        market_data_quality_json=None,
        bar_series_quality_json=None,
        risk_cost_evidence_json=None,
        analysis_evidence_json=payload["analysis_evidence_json"],
        trace_hash=digest,
    )


def test_store_appends_and_verifies_hash_chain(tmp_path):
    store = SQLiteDecisionTraceStore(tmp_path / "decisions.sqlite3")
    store.record(123456, trace())
    store.record(123456, trace("STALE_DATA"))
    assert store.count() == 2
    assert store.verify_chain()


def test_exact_retry_is_idempotent_but_conflicting_identity_is_rejected(tmp_path):
    store = SQLiteDecisionTraceStore(tmp_path / "decisions.sqlite3")
    item = trace()
    store.record(123456, item)
    store.record(123456, item)
    assert store.count() == 1
    with pytest.raises(ValueError, match="conflicting evidence"):
        store.record(999999, item)


def test_update_and_delete_are_blocked_by_append_only_triggers(tmp_path):
    path = tmp_path / "decisions.sqlite3"
    store = SQLiteDecisionTraceStore(path)
    store.record(123456, trace())
    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE decision_traces SET payload_json = '{}' WHERE sequence = 1")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM decision_traces WHERE sequence = 1")


def test_chain_verification_detects_payload_tampering(tmp_path):
    path = tmp_path / "decisions.sqlite3"
    store = SQLiteDecisionTraceStore(path)
    store.record(123456, trace())
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER decision_traces_no_update")
        connection.execute("UPDATE decision_traces SET payload_json = '{}' WHERE sequence = 1")
    assert not store.verify_chain()


def test_chain_verification_detects_account_identity_tampering(tmp_path):
    path = tmp_path / "decisions.sqlite3"
    store = SQLiteDecisionTraceStore(path)
    store.record(123456, trace())
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER decision_traces_no_update")
        connection.execute("UPDATE decision_traces SET account_login = 999999 WHERE sequence = 1")
    assert not store.verify_chain()


def test_store_rejects_non_durable_in_memory_database():
    with pytest.raises(ValueError, match="file-backed"):
        SQLiteDecisionTraceStore(":memory:")


def test_chain_verification_detects_decision_id_tampering(tmp_path):
    path = tmp_path / "decisions.sqlite3"
    store = SQLiteDecisionTraceStore(path)
    store.record(123456, trace())
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER decision_traces_no_update")
        connection.execute(
            "UPDATE decision_traces SET decision_id = ? WHERE sequence = 1", ("c" * 64,)
        )
    assert not store.verify_chain()
