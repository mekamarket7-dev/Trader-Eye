import base64
from dataclasses import replace
import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.models import AccountSnapshot
from trader_eye_persistence.postgres_repository import BrokerSyncResult
from trader_eye_cloud_core.ingestion import (
    AgentAuthHeaders,
    AgentAuthenticationError,
    AgentCredential,
    AgentKeyring,
    BrokerSnapshotPayload,
    CloudIngestionService,
    decode_snapshot_payload,
    sign_agent_request,
)


NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
SECRET = b"trader-eye-agent-test-key-material-32-bytes-minimum"


class FakeRepository:
    def __init__(self):
        self.calls = []

    def sync_snapshot(self, **kwargs):
        self.calls.append(kwargs)
        return BrokerSyncResult("account-uuid", True, 0, 0, 0, 0, 0, 0, 0, False)


def payload():
    account = AccountSnapshot(
        login=123456, server="Demo-Server", currency="USD",
        balance=Decimal("10000"), equity=Decimal("10000"),
        margin=Decimal("0"), margin_free=Decimal("10000"), leverage=100,
        captured_at_utc=NOW,
    )
    return BrokerSnapshotPayload(
        account=account, symbol_specs={}, positions=(), orders=(), deals=(),
        positions_complete=True, history_complete=True,
    )


def headers(body=b'{"snapshot":1}', *, sequence=1, timestamp=1000, agent="agent-1"):
    return sign_agent_request(
        agent_id=agent, secret=SECRET, timestamp_epoch=timestamp,
        nonce="a" * 32, sequence=sequence, raw_body=body,
    )


def test_valid_hmac_request_is_forwarded_with_monotonic_sequence():
    repository = FakeRepository()
    service = CloudIngestionService(repository, AgentKeyring({"agent-1": AgentCredential(SECRET, 123456, "Demo-Server", "USD")}))
    body = b'{"snapshot":1}'
    result = service.ingest(
        headers=headers(body, sequence=7), raw_body=body, snapshot=payload(), now_epoch=1000,
    )
    assert result.account_id == "account-uuid"
    assert len(repository.calls) == 1
    assert repository.calls[0]["agent_id"] == "agent-1"
    assert repository.calls[0]["request_sequence"] == 7
    assert repository.calls[0]["positions_complete"] is True
    assert repository.calls[0]["account_risk_state"] is None
    assert repository.calls[0]["account_risk_state_status"] == "SAFE_HOLD"


def test_tampered_body_and_invalid_signature_are_rejected_before_persistence():
    repository = FakeRepository()
    service = CloudIngestionService(repository, AgentKeyring({"agent-1": AgentCredential(SECRET, 123456, "Demo-Server", "USD")}))
    signed = headers(b'{"snapshot":1}')
    with pytest.raises(AgentAuthenticationError, match="signature"):
        service.ingest(
            headers=signed, raw_body=b'{"snapshot":2}', snapshot=payload(), now_epoch=1000,
        )
    assert repository.calls == []


def test_stale_timestamp_unknown_agent_and_invalid_sequence_are_rejected():
    service = CloudIngestionService(FakeRepository(), AgentKeyring({"agent-1": AgentCredential(SECRET, 123456, "Demo-Server", "USD")}))
    body = b'{"snapshot":1}'
    with pytest.raises(AgentAuthenticationError, match="clock window"):
        service.ingest(
            headers=headers(body, timestamp=900), raw_body=body, snapshot=payload(), now_epoch=1000,
        )
    with pytest.raises(AgentAuthenticationError, match="unknown agent"):
        service.ingest(
            headers=headers(body, agent="agent-unknown"), raw_body=body,
            snapshot=payload(), now_epoch=1000,
        )
    invalid = AgentAuthHeaders("agent-1", 1000, "a" * 32, 0, "0" * 64)
    with pytest.raises(AgentAuthenticationError, match="positive"):
        service.ingest(headers=invalid, raw_body=body, snapshot=payload(), now_epoch=1000)


def test_agent_keyring_loads_base64_secrets_from_runtime_environment():
    encoded = base64.b64encode(SECRET).decode("ascii")
    config = {"agent-1": {
        "secret_b64": encoded, "account_login": 123456,
        "broker_server": "Demo-Server", "account_currency": "USD",
    }}
    keyring = AgentKeyring.from_environment({"TRADER_EYE_AGENT_KEYS_JSON": json.dumps(config)})
    assert keyring.get("agent-1") == AgentCredential(SECRET, 123456, "Demo-Server", "USD")
    assert keyring.agent_ids == ("agent-1",)
    with pytest.raises(RuntimeError, match="not configured"):
        AgentKeyring.from_environment({})


def test_snapshot_decoder_builds_validated_domain_account():
    body = {
        "account": {
            "login": 123456, "server": "Demo-Server", "currency": "USD",
            "balance": "10000", "equity": "10000", "margin": "0",
            "margin_free": "10000", "leverage": 100,
            "captured_at_utc": NOW.isoformat(),
        },
        "symbol_specs": [], "positions": [], "orders": [], "deals": [],
        "quotes": [], "historical_orders": [], "account_kind": "DEMO",
        "observed_at_utc": NOW.isoformat(), "history_complete": True,
        "positions_complete": True,
    }
    decoded = decode_snapshot_payload(body)
    assert decoded.account.login == 123456
    assert decoded.account.equity == Decimal("10000")
    assert decoded.positions_complete is True
    body["positions_complete"] = "true"
    with pytest.raises(ValueError, match="must be booleans"):
        decode_snapshot_payload(body)



def test_snapshot_decoder_preserves_mt5_position_identifier():
    body = {
        "account": {
            "login": 123456, "server": "Demo-Server", "currency": "USD",
            "balance": "10000", "equity": "10000", "margin": "0",
            "margin_free": "10000", "leverage": 100,
            "captured_at_utc": NOW.isoformat(),
        },
        "symbol_specs": [], "positions": [{
            "ticket": 9001, "position_identifier": 7001, "symbol": "EURUSD",
            "side": "BUY", "volume": "0.10", "price_open": "1.1000",
            "stop_loss": "1.0950", "take_profit": "1.1100", "profit": "2",
            "time_utc": NOW.isoformat(),
        }], "orders": [], "deals": [], "quotes": [], "historical_orders": [],
        "account_kind": "DEMO", "observed_at_utc": NOW.isoformat(),
        "history_complete": True, "positions_complete": True,
    }
    decoded = decode_snapshot_payload(body)
    assert decoded.positions[0].ticket == 9001
    assert decoded.positions[0].position_identifier == 7001



def test_agent_credential_is_bound_to_exact_broker_account_before_persistence():
    repository = FakeRepository()
    service = CloudIngestionService(
        repository,
        AgentKeyring({"agent-1": AgentCredential(SECRET, 123456, "Demo-Server", "USD")}),
    )
    valid_payload = payload()
    wrong_account = replace(
        valid_payload,
        account=replace(valid_payload.account, login=999999),
    )
    body = b'{"snapshot":1}'
    with pytest.raises(AgentAuthenticationError, match="not authorized for this broker account"):
        service.ingest(
            headers=headers(body), raw_body=body, snapshot=wrong_account, now_epoch=1000,
        )
    assert repository.calls == []


def test_agent_keyring_rejects_unbound_legacy_secret_entries():
    with pytest.raises(ValueError, match="account-bound"):
        AgentKeyring({"agent-1": SECRET})


def test_cloud_ingestion_readiness_requires_repository_database_probe():
    class ReadyRepository(FakeRepository):
        def health_check(self):
            return True

    class NotReadyRepository(FakeRepository):
        def health_check(self):
            raise RuntimeError("database unavailable")

    keyring = AgentKeyring({"agent-1": AgentCredential(SECRET, 123456, "Demo-Server", "USD")})
    assert CloudIngestionService(ReadyRepository(), keyring).readiness() is True
    with pytest.raises(RuntimeError, match="database unavailable"):
        CloudIngestionService(NotReadyRepository(), keyring).readiness()
    assert CloudIngestionService(FakeRepository(), keyring).readiness() is False


def test_snapshot_decoder_accepts_explicit_risk_state_safe_hold_envelope():
    body = {
        "account": {
            "login": 123456, "server": "Demo-Server", "currency": "USD",
            "balance": "10000", "equity": "10000", "margin": "0",
            "margin_free": "10000", "leverage": 100,
            "captured_at_utc": NOW.isoformat(),
        },
        "symbol_specs": [], "positions": [], "orders": [], "deals": [],
        "quotes": [], "historical_orders": [], "account_kind": "DEMO",
        "observed_at_utc": NOW.isoformat(), "history_complete": False,
        "positions_complete": True, "account_risk_state": None,
        "account_risk_state_status": "SAFE_HOLD",
        "account_risk_state_error": "POLICY_CACHE_NOT_CONFIGURED",
    }
    decoded = decode_snapshot_payload(body)
    assert decoded.account_risk_state is None
    assert decoded.account_risk_state_status == "SAFE_HOLD"
    assert decoded.account_risk_state_error == "POLICY_CACHE_NOT_CONFIGURED"



def test_agent_keyring_reads_account_bound_credentials_from_mounted_secret_file(tmp_path):
    import base64
    import json

    secret = base64.b64encode(b"z" * 32).decode()
    secret_file = tmp_path / "agent-keys.json"
    secret_file.write_text(json.dumps({
        "agent-file": {
            "secret_b64": secret,
            "account_login": 123456,
            "broker_server": "Demo-Server",
            "account_currency": "USD",
        }
    }), encoding="utf-8")
    keyring = AgentKeyring.from_environment({
        "TRADER_EYE_AGENT_KEYS_JSON_FILE": str(secret_file),
    })
    credential = keyring.get("agent-file")
    assert credential is not None
    assert credential.secret == b"z" * 32
    assert credential.account_login == 123456


def test_agent_keyring_rejects_ambiguous_inline_and_file_secrets(tmp_path):
    secret_file = tmp_path / "agent-keys.json"
    secret_file.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="either TRADER_EYE_AGENT_KEYS_JSON"):
        AgentKeyring.from_environment({
            "TRADER_EYE_AGENT_KEYS_JSON": "{}",
            "TRADER_EYE_AGENT_KEYS_JSON_FILE": str(secret_file),
        })



def test_raw_ingress_authenticates_before_parsing_untrusted_json():
    service = CloudIngestionService(
        FakeRepository(),
        AgentKeyring({"agent-1": AgentCredential(SECRET, 123456, "Demo-Server", "USD")}),
    )
    malformed_json = b"not-json"
    invalid_signature = headers(b"different-body")
    with pytest.raises(AgentAuthenticationError, match="signature"):
        service.ingest_raw(
            headers=invalid_signature,
            raw_body=malformed_json,
            now_epoch=1000,
        )


def test_raw_ingress_parses_json_only_after_valid_hmac_and_never_persists_invalid_body():
    repository = FakeRepository()
    service = CloudIngestionService(
        repository,
        AgentKeyring({"agent-1": AgentCredential(SECRET, 123456, "Demo-Server", "USD")}),
    )
    malformed_json = b"not-json"
    signed = sign_agent_request(
        agent_id="agent-1",
        secret=SECRET,
        timestamp_epoch=1000,
        nonce="b" * 32,
        sequence=1,
        raw_body=malformed_json,
    )
    with pytest.raises(json.JSONDecodeError):
        service.ingest_raw(
            headers=signed,
            raw_body=malformed_json,
            now_epoch=1000,
        )
    assert repository.calls == []



def test_snapshot_decoder_preserves_mt5_order_magic_and_comment_tags():
    body = {
        "account": {
            "login": 123456, "server": "Demo-Server", "currency": "USD",
            "balance": "10000", "equity": "10000", "margin": "0",
            "margin_free": "10000", "leverage": 100,
            "captured_at_utc": NOW.isoformat(),
        },
        "symbol_specs": [],
        "positions": [],
        "orders": [{
            "ticket": 201, "symbol": "EURUSD", "order_type": "BUY_LIMIT",
            "volume_initial": "0.10", "volume_current": "0.10",
            "price_open": "1.0900", "stop_loss": "1.0850",
            "take_profit": "1.1000", "time_setup_utc": NOW.isoformat(),
            "magic": 123456789, "comment": "TE1-aabbccddeeff001122334455",
        }],
        "deals": [],
        "quotes": [],
        "historical_orders": [{
            "ticket": 202, "position_id": None, "symbol": "EURUSD",
            "order_type": "BUY_LIMIT", "state": "PLACED",
            "volume_initial": "0.10", "volume_current": "0.10",
            "price_open": "1.0900", "price_current": "1.0900",
            "stop_loss": "1.0850", "take_profit": "1.1000",
            "setup_at_utc": NOW.isoformat(), "done_at_utc": None,
            "setup_time_msc": 1000, "done_time_msc": 0,
            "magic": 123456789, "comment": "TE1-aabbccddeeff001122334455",
        }],
        "account_kind": "DEMO", "observed_at_utc": NOW.isoformat(),
        "history_complete": True, "positions_complete": True,
    }
    decoded = decode_snapshot_payload(body)
    assert decoded.orders[0].magic == 123456789
    assert decoded.orders[0].comment.startswith("TE1-")
    assert decoded.historical_orders[0].magic == 123456789
    assert decoded.historical_orders[0].comment == decoded.orders[0].comment
