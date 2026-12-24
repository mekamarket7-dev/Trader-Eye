import base64
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from trader_eye_risk.policy import verify_policy_envelope

_script_path = Path(__file__).resolve().parents[2] / "scripts" / "set_risk_kill_switch.py"
_script_spec = importlib.util.spec_from_file_location("trader_eye_kill_switch_script", _script_path)
assert _script_spec is not None and _script_spec.loader is not None
_script_module = importlib.util.module_from_spec(_script_spec)
_script_spec.loader.exec_module(_script_module)
main = _script_module.main


NOW = datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)


class FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz is not None else NOW.replace(tzinfo=None)


PRIVATE = bytes(range(32))
PUBLIC = Ed25519PrivateKey.from_private_bytes(PRIVATE).public_key().public_bytes(
    Encoding.Raw, PublicFormat.Raw
)


def payload():
    return {
        "policy_id": "kill-switch-test",
        "version": 4,
        "account_login": 123456,
        "broker_server": "Demo-Server",
        "issued_at_utc": (NOW - timedelta(minutes=5)).isoformat(),
        "expires_at_utc": (NOW + timedelta(hours=1)).isoformat(),
        "allowed_symbols": ["EURUSD"],
        "risk_per_trade_fraction": "0.01",
        "max_daily_loss_fraction": "0.03",
        "max_drawdown_fraction": "0.10",
        "max_spread_points": "30",
        "max_margin_utilization_fraction": "0.50",
        "max_total_open_risk_fraction": "0.02",
        "max_symbol_open_risk_fraction": "0.015",
        "max_open_positions": 5,
        "kill_switch": False,
    }


def test_cli_issues_new_signed_emergency_kill_switch_policy(tmp_path, monkeypatch):
    monkeypatch.setattr(_script_module, "datetime", FrozenDateTime)
    source = tmp_path / "policy.json"
    output = tmp_path / "kill-switch.json"
    source.write_text(json.dumps(payload()), encoding="utf-8")
    monkeypatch.setenv("TRADER_EYE_POLICY_PRIVATE_KEY_B64", base64.b64encode(PRIVATE).decode())

    result = main([
        str(source), str(output), "--enable", "--version", "5",
        "--expires-at-utc", (NOW + timedelta(minutes=30)).isoformat(),
    ])

    assert result == 0
    envelope = json.loads(output.read_text(encoding="utf-8"))
    policy = verify_policy_envelope(envelope, PUBLIC)
    assert policy.version == 5
    assert policy.kill_switch is True
    assert policy.account_login == 123456


def test_cli_refuses_to_disable_kill_switch_without_explicit_resume_phrase(tmp_path, monkeypatch):
    source = tmp_path / "policy.json"
    output = tmp_path / "resume.json"
    source.write_text(json.dumps(payload()), encoding="utf-8")
    monkeypatch.setenv("TRADER_EYE_POLICY_PRIVATE_KEY_B64", base64.b64encode(PRIVATE).decode())

    result = main([
        str(source), str(output), "--disable", "--version", "5",
        "--expires-at-utc", (NOW + timedelta(minutes=30)).isoformat(),
    ])

    assert result == 2
    assert not output.exists()


def test_cli_refuses_policy_version_rollback(tmp_path, monkeypatch):
    source = tmp_path / "policy.json"
    output = tmp_path / "rollback.json"
    source.write_text(json.dumps(payload()), encoding="utf-8")
    monkeypatch.setenv("TRADER_EYE_POLICY_PRIVATE_KEY_B64", base64.b64encode(PRIVATE).decode())

    result = main([
        str(source), str(output), "--enable", "--version", "4",
        "--expires-at-utc", (NOW + timedelta(minutes=30)).isoformat(),
    ])

    assert result == 3
    assert not output.exists()


def test_cli_requires_explicit_phrase_to_resume_with_a_new_signed_policy(tmp_path, monkeypatch):
    monkeypatch.setattr(_script_module, "datetime", FrozenDateTime)
    source = tmp_path / "policy.json"
    output = tmp_path / "resume.json"
    source.write_text(json.dumps(payload()), encoding="utf-8")
    monkeypatch.setenv("TRADER_EYE_POLICY_PRIVATE_KEY_B64", base64.b64encode(PRIVATE).decode())

    result = main([
        str(source), str(output), "--disable", "--confirm-resume", "RESUME_TRADING",
        "--version", "5", "--expires-at-utc", (NOW + timedelta(minutes=30)).isoformat(),
    ])

    assert result == 0
    policy = verify_policy_envelope(json.loads(output.read_text(encoding="utf-8")), PUBLIC)
    assert policy.version == 5
    assert policy.kill_switch is False
