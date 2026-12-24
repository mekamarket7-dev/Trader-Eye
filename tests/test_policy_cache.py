from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from trader_eye_agent.local_state.policy_cache import LocalPolicyCache, PolicyCacheError
from trader_eye_risk.policy import RiskPolicy, canonical_policy_bytes, sign_policy


NOW = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
PRIVATE_KEY = bytes(range(32))
PUBLIC_KEY = Ed25519PrivateKey.from_private_bytes(PRIVATE_KEY).public_key().public_bytes(
    Encoding.Raw, PublicFormat.Raw
)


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
        max_total_open_risk_fraction=Decimal("0.02"),
        max_symbol_open_risk_fraction=Decimal("0.015"),
        max_open_positions=3,
    )


def test_policy_cache_installs_and_reloads_ed25519_authenticated_policy(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", PUBLIC_KEY)
    installed = cache.install(sign_policy(policy(), PRIVATE_KEY), NOW)
    assert cache.load(NOW) == installed


def test_policy_cache_rejects_tampered_envelope(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", PUBLIC_KEY)
    envelope = sign_policy(policy(), PRIVATE_KEY)
    envelope["payload"]["kill_switch"] = True
    with pytest.raises(ValueError, match="signature"):
        cache.install(envelope, NOW)


def test_policy_cache_rejects_wrong_public_key(tmp_path):
    other_private = bytes(reversed(range(32)))
    other_public = Ed25519PrivateKey.from_private_bytes(other_private).public_key().public_bytes(
        Encoding.Raw, PublicFormat.Raw
    )
    cache = LocalPolicyCache(tmp_path / "policy.json", other_public)
    with pytest.raises(ValueError, match="signature"):
        cache.install(sign_policy(policy(), PRIVATE_KEY), NOW)


def test_policy_cache_rejects_policy_rollback(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", PUBLIC_KEY)
    cache.install(sign_policy(policy(2), PRIVATE_KEY), NOW)
    with pytest.raises(PolicyCacheError, match="rollback"):
        cache.install(sign_policy(policy(1), PRIVATE_KEY), NOW)


def test_policy_cache_fails_closed_when_expired(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", PUBLIC_KEY)
    cache.install(sign_policy(policy(), PRIVATE_KEY), NOW)
    with pytest.raises(PolicyCacheError, match="expired"):
        cache.load(NOW + timedelta(hours=2))


def test_expired_policy_can_be_renewed_without_allowing_rollback(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", PUBLIC_KEY)
    expired = policy(1, expires=NOW + timedelta(minutes=1))
    cache.install(sign_policy(expired, PRIVATE_KEY), NOW)
    renewal_time = NOW + timedelta(minutes=2)
    renewed = RiskPolicy(
        policy_id="demo-policy", version=2, account_login=123456,
        broker_server="Demo-Server", issued_at_utc=renewal_time - timedelta(seconds=1),
        expires_at_utc=renewal_time + timedelta(hours=1), allowed_symbols=("EURUSD",),
        risk_per_trade_fraction=Decimal("0.01"),
        max_daily_loss_fraction=Decimal("0.03"),
        max_drawdown_fraction=Decimal("0.10"),
        max_spread_points=Decimal("30"),
        max_margin_utilization_fraction=Decimal("0.50"),
        max_total_open_risk_fraction=Decimal("0.02"),
        max_symbol_open_risk_fraction=Decimal("0.015"), max_open_positions=3,
    )
    cache.install(sign_policy(renewed, PRIVATE_KEY), renewal_time)
    assert cache.load(renewal_time) == renewed


def test_policy_parser_rejects_truthy_string_for_kill_switch():
    envelope = sign_policy(policy(), PRIVATE_KEY)
    envelope["payload"]["kill_switch"] = "false"
    envelope["signature"] = Ed25519PrivateKey.from_private_bytes(PRIVATE_KEY).sign(
        canonical_policy_bytes(envelope["payload"])
    ).hex()
    with pytest.raises(ValueError, match="boolean"):
        LocalPolicyCache(__import__("pathlib").Path("unused.json"), PUBLIC_KEY).install(
            envelope, NOW
        )


def test_policy_cache_rejects_hmac_envelopes():
    cache = LocalPolicyCache(__import__("pathlib").Path("unused.json"), PUBLIC_KEY)
    envelope = sign_policy(policy(), PRIVATE_KEY)
    envelope["algorithm"] = "HMAC-SHA256"
    with pytest.raises(ValueError, match="algorithm"):
        cache.install(envelope, NOW)


def test_policy_cache_rejects_policy_identity_change(tmp_path):
    cache = LocalPolicyCache(tmp_path / "policy.json", PUBLIC_KEY)
    cache.install(sign_policy(policy(), PRIVATE_KEY), NOW)
    changed = RiskPolicy(
        policy_id="different-policy", version=2, account_login=123456,
        broker_server="Demo-Server", issued_at_utc=NOW - timedelta(minutes=1),
        expires_at_utc=NOW + timedelta(hours=1), allowed_symbols=("EURUSD",),
        risk_per_trade_fraction=Decimal("0.01"),
        max_daily_loss_fraction=Decimal("0.03"),
        max_drawdown_fraction=Decimal("0.10"),
        max_spread_points=Decimal("30"),
        max_margin_utilization_fraction=Decimal("0.50"),
        max_total_open_risk_fraction=Decimal("0.02"),
        max_symbol_open_risk_fraction=Decimal("0.015"), max_open_positions=3,
    )
    with pytest.raises(PolicyCacheError, match="identity"):
        cache.install(sign_policy(changed, PRIVATE_KEY), NOW)
