import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest

import trader_eye_agent.cloud_client as cloud_client
from trader_eye_agent.cloud_client import (
    CloudSnapshotSender,
    SQLiteRequestSequenceStore,
    build_cloud_snapshot_payload,
)
from trader_eye_cloud_core.ingestion import (
    AgentAuthHeaders,
    AgentCredential,
    AgentKeyring,
    CloudIngestionService,
)
from trader_eye_persistence.postgres_repository import BrokerSyncResult


SECRET = b"windows-agent-test-key-material-at-least-32-bytes"


class FakeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def read(self, limit):
        assert limit == 64_000
        return b'{"account_id":"account-uuid"}'


def test_sequence_store_is_monotonic_across_restarts(tmp_path):
    path = tmp_path / "agent-sequence.sqlite3"
    with SQLiteRequestSequenceStore(path) as store:
        assert store.next_sequence("agent-a") == 1
        assert store.next_sequence("agent-a") == 2
        assert store.next_sequence("agent-b") == 1
    with SQLiteRequestSequenceStore(path) as reopened:
        assert reopened.next_sequence("agent-a") == 3


def test_sender_requires_https_and_strong_agent_key(tmp_path):
    with SQLiteRequestSequenceStore(tmp_path / "seq.sqlite3") as store:
        with pytest.raises(ValueError, match="HTTPS"):
            CloudSnapshotSender(
                base_url="http://cloud.example", agent_id="agent-a",
                hmac_secret=SECRET, sequence_store=store,
            )
        with pytest.raises(ValueError, match="32 bytes"):
            CloudSnapshotSender(
                base_url="https://cloud.example", agent_id="agent-a",
                hmac_secret=b"short", sequence_store=store,
            )


def test_sender_signs_exact_body_and_uses_durable_sequence(tmp_path, monkeypatch):
    captured = {}

    class CapturingOpener:
        def open(self, request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return FakeResponse()

    monkeypatch.setattr(cloud_client, "build_opener", lambda *_args: CapturingOpener())
    monkeypatch.setattr(cloud_client.time, "time", lambda: 1_000)
    monkeypatch.setattr(cloud_client.secrets, "token_hex", lambda _: "a" * 32)
    payload = {"snapshot": {"equity": "10000.00"}}
    with SQLiteRequestSequenceStore(tmp_path / "seq.sqlite3") as store:
        sender = CloudSnapshotSender(
            base_url="https://cloud.example/", agent_id="agent-a",
            hmac_secret=SECRET, sequence_store=store,
        )
        receipt = sender.send(payload)
        assert receipt.sequence == 1
        assert receipt.response_body["account_id"] == "account-uuid"
        assert captured["timeout"] == 10.0
        request = captured["request"]
        assert request.full_url == "https://cloud.example/internal/v1/mt5/snapshot"
        headers = {key.lower(): value for key, value in request.header_items()}
        body = request.data
        assert body == json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
        digest = hashlib.sha256(body).hexdigest()
        message = f"agent-a\n1000\n{'a' * 32}\n1\n{digest}".encode()
        expected = hmac.new(SECRET, message, hashlib.sha256).hexdigest()
        assert headers["x-trader-eye-signature"] == expected
        assert headers["x-trader-eye-sequence"] == "1"


def test_sender_maps_snapshot_to_wire_contract_and_marks_history_unverified():
    captured = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc).isoformat()
    local = {
        "account": {"login": 123456, "equity": "10000"},
        "symbols": {"EURUSD": {"symbol": "EURUSD"}},
        "quotes": {"EURUSD": {"symbol": "EURUSD"}},
        "positions": [], "orders": [], "deals": [], "historical_orders": [],
        "captured_at_utc": captured,
        "positions_complete": True,
    }
    payload = build_cloud_snapshot_payload(local)
    assert payload["symbol_specs"] == [{"symbol": "EURUSD"}]
    assert payload["quotes"] == [{"symbol": "EURUSD"}]
    assert payload["history_complete"] is False
    assert payload["positions_complete"] is True
    assert payload["account_risk_state"] is None
    assert payload["account_risk_state_status"] == "SAFE_HOLD"
    assert payload["account_risk_state_error"] is None
    local["history_complete"] = True
    assert build_cloud_snapshot_payload(local)["history_complete"] is True


def test_agent_key_decoder_requires_valid_base64_and_minimum_length():
    encoded = base64.b64encode(SECRET).decode("ascii")
    assert CloudSnapshotSender.secret_from_base64(encoded) == SECRET
    with pytest.raises(ValueError, match="base64"):
        CloudSnapshotSender.secret_from_base64("not-base64!")
    with pytest.raises(ValueError, match="32 bytes"):
        CloudSnapshotSender.secret_from_base64(base64.b64encode(b"short").decode())



def test_windows_sender_round_trips_signed_snapshot_through_cloud_ingress(tmp_path, monkeypatch):
    repository_calls = []

    class Repository:
        def sync_snapshot(self, **kwargs):
            repository_calls.append(kwargs)
            return BrokerSyncResult("account-uuid", True, 0, 0, 0, 0, 0, 0, 0, False)

    service = CloudIngestionService(
        Repository(),
        AgentKeyring({
            "agent-a": AgentCredential(SECRET, 123456, "Demo-Server", "USD"),
        }),
    )

    class InProcessResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self, limit):
            assert limit == 64_000
            return b'{"account_id":"account-uuid"}'

    class InProcessIngress:
        def open(self, request, timeout):
            assert timeout == 10.0
            headers = {key.lower(): value for key, value in request.header_items()}
            auth = AgentAuthHeaders(
                agent_id=headers["x-trader-eye-agent-id"],
                timestamp_epoch=int(headers["x-trader-eye-timestamp"]),
                nonce=headers["x-trader-eye-nonce"],
                sequence=int(headers["x-trader-eye-sequence"]),
                signature=headers["x-trader-eye-signature"],
            )
            service.ingest_raw(
                headers=auth,
                raw_body=request.data,
                now_epoch=1_000,
            )
            return InProcessResponse()

    monkeypatch.setattr(cloud_client, "build_opener", lambda *_args: InProcessIngress())
    monkeypatch.setattr(cloud_client.time, "time", lambda: 1_000)
    monkeypatch.setattr(cloud_client.secrets, "token_hex", lambda _: "b" * 32)

    captured = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    local_snapshot = {
        "account": {
            "login": 123456,
            "server": "Demo-Server",
            "currency": "USD",
            "balance": "10000",
            "equity": "10000",
            "margin": "0",
            "margin_free": "10000",
            "leverage": 100,
            "captured_at_utc": captured.isoformat(),
        },
        "symbols": {},
        "quotes": {},
        "positions": [],
        "orders": [],
        "deals": [],
        "historical_orders": [],
        "captured_at_utc": (captured + timedelta(seconds=1)).isoformat(),
        "history_complete": False,
        "positions_complete": True,
        "account_risk_state": None,
        "account_risk_state_status": "SAFE_HOLD",
        "account_risk_state_error": "BROKER_HISTORY_INCOMPLETE",
    }

    with SQLiteRequestSequenceStore(tmp_path / "seq.sqlite3") as store:
        sender = CloudSnapshotSender(
            base_url="https://cloud.example",
            agent_id="agent-a",
            hmac_secret=SECRET,
            sequence_store=store,
        )
        receipt = sender.send(build_cloud_snapshot_payload(local_snapshot))

    assert receipt.sequence == 1
    assert receipt.response_body["account_id"] == "account-uuid"
    assert len(repository_calls) == 1
    assert repository_calls[0]["account"].login == 123456
    assert repository_calls[0]["history_complete"] is False
    assert repository_calls[0]["positions_complete"] is True
    assert repository_calls[0]["account_risk_state_status"] == "SAFE_HOLD"
    assert repository_calls[0]["account_risk_state_error"] == "BROKER_HISTORY_INCOMPLETE"
