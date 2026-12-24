from datetime import datetime, timezone
from decimal import Decimal
import json

import pytest

from trader_eye_cloud_core.ingestion import (
    AgentAuthHeaders, AgentCredential, AgentKeyring, CloudIngestionService,
    sign_agent_request,
)
from trader_eye_cloud_core.market_bars import CloudMarketBarsIngestionService


SECRET = b"market-bars-ingestion-test-key-material-32-bytes"
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


class SnapshotRepository:
    def health_check(self):
        return False

    def sync_snapshot(self, **kwargs):
        raise AssertionError("snapshot path must not be called")


class BarsRepository:
    def __init__(self):
        self.calls = []

    def sync_market_bars(self, **kwargs):
        self.calls.append(kwargs)
        return {"received": len(kwargs["bars"]), "inserted": len(kwargs["bars"]), "unchanged": 0}


def raw_payload():
    return {
        "account": {"login": 123456, "server": "Demo-Server", "currency": "USD"},
        "bars": [{
            "symbol": "EURUSD", "timeframe": "M5",
            "open_time_utc": "2026-12-24T11:50:00+00:00",
            "open": "1.10000", "high": "1.10100", "low": "1.09900", "close": "1.10050",
            "tick_volume": 42, "spread_points": 12, "real_volume": 0,
            "captured_at_utc": NOW.isoformat(), "source": "MT5",
        }],
    }


def signed_request(payload, *, sequence=4):
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    headers = sign_agent_request(
        agent_id="agent-1", secret=SECRET, timestamp_epoch=1000,
        nonce="a" * 32, sequence=sequence, raw_body=body,
    )
    return headers, body


def service(repository):
    keyring = AgentKeyring({
        "agent-1": AgentCredential(SECRET, 123456, "Demo-Server", "USD")
    })
    authenticator = CloudIngestionService(SnapshotRepository(), keyring)
    return CloudMarketBarsIngestionService(repository, keyring, authenticator)


def test_authenticated_market_bar_batch_is_account_bound_and_persisted():
    repository = BarsRepository()
    payload = raw_payload()
    headers, body = signed_request(payload)
    result = service(repository).ingest_raw(headers=headers, raw_body=body, now_epoch=1000)
    assert result == {"received": 1, "inserted": 1, "unchanged": 0}
    assert repository.calls[0]["account_login"] == 123456
    assert repository.calls[0]["agent_id"] == "agent-1"
    assert repository.calls[0]["request_sequence"] == 4
    assert repository.calls[0]["bars"][0].tick_volume == 42


def test_market_bar_batch_rejects_wrong_account_and_tampered_signature():
    repository = BarsRepository()
    payload = raw_payload()
    payload["account"]["login"] = 999999
    headers, body = signed_request(payload)
    with pytest.raises(PermissionError, match="not authorized"):
        service(repository).ingest_raw(headers=headers, raw_body=body, now_epoch=1000)
    headers, body = signed_request(raw_payload())
    with pytest.raises(PermissionError, match="signature"):
        service(repository).ingest_raw(headers=headers, raw_body=body + b" ", now_epoch=1000)
    assert repository.calls == []


def test_market_bar_batch_rejects_forming_bar_and_unknown_fields():
    repository = BarsRepository()
    payload = raw_payload()
    payload["bars"][0]["captured_at_utc"] = "2026-12-24T11:51:00+00:00"
    headers, body = signed_request(payload)
    with pytest.raises(ValueError, match="forming"):
        service(repository).ingest_raw(headers=headers, raw_body=body, now_epoch=1000)
    payload = raw_payload()
    payload["bars"][0]["untrusted"] = True
    headers, body = signed_request(payload)
    with pytest.raises(ValueError, match="fields"):
        service(repository).ingest_raw(headers=headers, raw_body=body, now_epoch=1000)
    assert repository.calls == []
