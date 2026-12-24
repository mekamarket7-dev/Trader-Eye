from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_agent.local_state.policy_cache import LocalPolicyCache, PolicyCacheError
from trader_eye_risk.policy import RiskPolicy, sign_policy


NOW = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
SECRET = b"test-only-secret-material-at-least-32-bytes"


def policy(version=1, expires=None):
    return RiskPolicy(
        policy_id="demo-policy", version=version, account_login=123456,
        broker_server="Demo-Server", issued_at_utc=NOW - timedelta(minutes=1),
        expires_at_utc=expires or NOW + timedelta(hours=1), allowed_symbols=("EURUSD",),
        risk_per_trade_fraction=Decimal("0.01"),
        max_daily_loss_fraction=Decimal("0.03"),
        max_drawdown_fraction=Decimal("0.10"),
        max_spread_points=Decimal("30"),
        max_margin_utilization_fraction=Decimal("0.50"),
        max_open_positions=3,
    )


def test_policy_cache_installs_and_reloads_authenticated_policy(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", SECRET)
    installed = cache.install(sign_policy(policy(), SECRET), NOW)
    assert cache.load(NOW) == installed


def test_policy_cache_rejects_tampered_envelope(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", SECRET)
    envelope = sign_policy(policy(), SECRET)
    envelope["payload"]["kill_switch"] = True
    with pytest.raises(ValueError, match="signature"):
        cache.install(envelope, NOW)


def test_policy_cache_rejects_policy_rollback(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", SECRET)
    cache.install(sign_policy(policy(2), SECRET), NOW)
    with pytest.raises(PolicyCacheError, match="rollback"):
        cache.install(sign_policy(policy(1), SECRET), NOW)


def test_policy_cache_fails_closed_when_expired(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", SECRET)
    cache.install(sign_policy(policy(), SECRET), NOW)
    with pytest.raises(PolicyCacheError, match="expired"):
        cache.load(NOW + timedelta(hours=2))


def test_expired_policy_can_be_renewed_without_allowing_rollback(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", SECRET)
    expired = policy(1, expires=NOW + timedelta(minutes=1))
    cache.install(sign_policy(expired, SECRET), NOW)
    renewal_time = NOW + timedelta(minutes=2)
    renewed = RiskPolicy(
        policy_id="demo-policy", version=2, account_login=123456,
        broker_server="Demo-Server", issued_at_utc=renewal_time - timedelta(seconds=1),
        expires_at_utc=renewal_time + timedelta(hours=1), allowed_symbols=("EURUSD",),
        risk_per_trade_fraction=Decimal("0.01"),
        max_daily_loss_fraction=Decimal("0.03"),
        max_drawdown_fraction=Decimal("0.10"),
        max_spread_points=Decimal("30"),
        max_margin_utilization_fraction=Decimal("0.50"), max_open_positions=3,
    )
    cache.install(sign_policy(renewed, SECRET), renewal_time)
    assert cache.load(renewal_time) == renewed


def test_policy_parser_rejects_truthy_string_for_kill_switch():
    envelope = sign_policy(policy(), SECRET)
    envelope["payload"]["kill_switch"] = "false"
    from trader_eye_risk.policy import canonical_policy_bytes
    import hashlib
    import hmac
    envelope["signature"] = hmac.new(
        SECRET, canonical_policy_bytes(envelope["payload"]), hashlib.sha256
    ).hexdigest()
    with pytest.raises(ValueError, match="boolean"):
        cache = LocalPolicyCache(__import__("pathlib").Path("unused.json"), SECRET)
        cache.install(envelope, NOW)
