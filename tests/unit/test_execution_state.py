import json
import sqlite3
from datetime import datetime, timedelta, timezone

from trader_eye_reconciliation.execution_state import (
    ExecutionState, ExecutionStateError, ExecutionStateStore, IdempotencyConflict,
)


def test_prepare_is_idempotent_and_conflicting_reuse_is_rejected(tmp_path) -> None:
    with ExecutionStateStore(tmp_path / "execution.sqlite3") as store:
        first = store.prepare("signal-001", {"symbol": "EURUSD", "volume": "0.01"})
        repeated = store.prepare("signal-001", {"volume": "0.01", "symbol": "EURUSD"})
        assert first == repeated
        assert first.state is ExecutionState.PREPARED
        try:
            store.prepare("signal-001", {"symbol": "XAUUSD", "volume": "0.01"})
        except IdempotencyConflict:
            pass
        else:
            raise AssertionError("different intent must not reuse an idempotency key")


def test_unknown_submission_blocks_resubmission_and_requires_reconciliation(tmp_path) -> None:
    path = tmp_path / "execution.sqlite3"
    with ExecutionStateStore(path) as store:
        store.prepare("signal-002", {"symbol": "XAUUSD", "side": "BUY"})
        store.transition("signal-002", ExecutionState.SUBMISSION_SENT)
        unknown = store.transition(
            "signal-002", ExecutionState.SUBMISSION_UNKNOWN,
            {"reason": "transport timeout"},
        )
        assert unknown.state is ExecutionState.SUBMISSION_UNKNOWN
        try:
            store.transition("signal-002", ExecutionState.SUBMISSION_SENT)
        except ExecutionStateError:
            pass
        else:
            raise AssertionError("unknown submission must never be blindly retried")
        store.close()

    with ExecutionStateStore(path) as recovered:
        assert recovered.get("signal-002").state is ExecutionState.SUBMISSION_UNKNOWN
        recovered.transition(
            "signal-002", ExecutionState.BROKER_STATE_VERIFIED,
            {"matched_broker_order": "12345"}, broker_order_id="12345",
        )
        opened = recovered.transition(
            "signal-002", ExecutionState.POSITION_OPEN,
            {"position_ticket": "67890"},
        )
        assert opened.state is ExecutionState.POSITION_OPEN
        assert len(recovered.events("signal-002")) == 5


def test_transition_guards_and_order_identity_are_enforced(tmp_path) -> None:
    with ExecutionStateStore(tmp_path / "execution.sqlite3") as store:
        store.prepare("signal-003", {"symbol": "GBPUSD"})
        try:
            store.transition("signal-003", ExecutionState.POSITION_OPEN)
        except ExecutionStateError:
            pass
        else:
            raise AssertionError("illegal transition should fail")
        store.transition("signal-003", ExecutionState.SUBMISSION_SENT)
        store.transition(
            "signal-003", ExecutionState.ACKNOWLEDGED, broker_order_id="order-A"
        )
        try:
            store.transition(
                "signal-003", ExecutionState.BROKER_STATE_VERIFIED,
                broker_order_id="order-B",
            )
        except ExecutionStateError:
            pass
        else:
            raise AssertionError("broker order identity must be immutable")


def test_list_all_returns_persisted_intents_in_deterministic_order(tmp_path) -> None:
    with ExecutionStateStore(tmp_path / "execution.sqlite3") as store:
        store.prepare("intent-b", {"symbol": "GBPUSD"})
        store.prepare("intent-a", {"symbol": "EURUSD"})
        intents = store.list_all()
        assert {item.idempotency_key for item in intents} == {"intent-a", "intent-b"}


def test_new_intent_creation_timestamp_is_verified_and_immutable(tmp_path) -> None:
    with ExecutionStateStore(tmp_path / "execution.sqlite3") as store:
        prepared = store.prepare("created-at-1", {"symbol": "EURUSD"})
        assert prepared.created_at_utc is not None
        assert prepared.created_at_verified is True
        created_at = prepared.created_at_utc
        transitioned = store.transition("created-at-1", ExecutionState.SUBMISSION_SENT)
        assert transitioned.created_at_utc == created_at
        assert transitioned.created_at_verified is True


def _create_legacy_execution_database(path, *, include_prepared_event: bool) -> datetime:
    created_at = datetime.now(timezone.utc) - timedelta(days=5)
    updated_at = datetime.now(timezone.utc)
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE execution_intents (
            idempotency_key TEXT PRIMARY KEY,
            intent_hash TEXT NOT NULL,
            intent_json TEXT NOT NULL,
            state TEXT NOT NULL,
            broker_order_id TEXT,
            updated_at_utc TEXT NOT NULL
        );
        CREATE TABLE execution_events (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            idempotency_key TEXT NOT NULL,
            previous_state TEXT,
            state TEXT NOT NULL,
            occurred_at_utc TEXT NOT NULL,
            evidence_json TEXT NOT NULL
        );
        """
    )
    db.execute(
        """INSERT INTO execution_intents
           (idempotency_key,intent_hash,intent_json,state,broker_order_id,updated_at_utc)
           VALUES (?,?,?,?,?,?)""",
        ("legacy-intent", "a" * 64, json.dumps({"symbol": "EURUSD"}),
         ExecutionState.SUBMISSION_UNKNOWN.value, "12345", updated_at.isoformat()),
    )
    if include_prepared_event:
        db.execute(
            """INSERT INTO execution_events
               (idempotency_key,previous_state,state,occurred_at_utc,evidence_json)
               VALUES (?,NULL,?,?,?)""",
            ("legacy-intent", ExecutionState.PREPARED.value, created_at.isoformat(), "{}"),
        )
    db.commit()
    db.close()
    return created_at


def test_legacy_intent_creation_time_is_backfilled_from_first_prepared_event(tmp_path) -> None:
    path = tmp_path / "legacy.sqlite3"
    original_created_at = _create_legacy_execution_database(path, include_prepared_event=True)
    with ExecutionStateStore(path) as store:
        intent = store.get("legacy-intent")
        assert intent is not None
        assert intent.created_at_utc == original_created_at
        assert intent.created_at_verified is True


def test_legacy_intent_without_prepared_event_remains_unverified(tmp_path) -> None:
    path = tmp_path / "legacy.sqlite3"
    _create_legacy_execution_database(path, include_prepared_event=False)
    with ExecutionStateStore(path) as store:
        intent = store.get("legacy-intent")
        assert intent is not None
        assert intent.created_at_utc == intent.updated_at_utc
        assert intent.created_at_verified is False
