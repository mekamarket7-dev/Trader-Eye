from datetime import datetime, timedelta, timezone

import pytest

from trader_eye_agent.local_state.policy_cache import LocalPolicyCache, PolicyCacheError
from trader_eye_risk.policy import RiskPolicy, sign_policy


NOW = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
SECRET = b"test-only-secret-material-at-least-32-bytes"


def policy(version=1):
    return RiskPolicy(
        policy_id="demo-policy", version=version, account_login=123456,
        broker_server="Demo-Server", issued_at_utc=NOW - timedelta(minutes=1),
        expires_at_utc=NOW + timedelta(hours=1), allowed_symbols=("EURUSD",),
        risk_per_trade_fraction=__import__("decimal").Decimal("0.01"),
        max_daily_loss_fraction=__import__("decimal").Decimal("0.03"),
        max_drawdown_fraction=__import__("decimal").Decimal("0.10"),
        max_spread_points=__import__("decimal").Decimal("30"),
        max_margin_utilization_fraction=__import__("decimal").Decimal("0.50"),
        max_open_positions=3,
    )


def test_policy_cache_installs_and_reloads_authenticated_policy(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", SECRET)
    installed = cache.install(sign_policy(policy(), SECRET), NOW)
    loaded = cache.load(NOW)
    assert loaded == installed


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
