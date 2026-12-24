import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone

import pytest

import trader_eye_agent.cloud_client as cloud_client
from trader_eye_agent.cloud_client import (
    CloudSnapshotSender,
    SQLiteRequestSequenceStore,
    build_cloud_snapshot_payload,
)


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
