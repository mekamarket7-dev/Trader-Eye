from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from trader_eye_risk.broker_evidence import (
    BrokerCostProfile,
    BrokerEvidenceRegistry,
    BrokerSessionCalendar,
    WeeklySessionWindow,
    load_broker_evidence_registry,
)
from trader_eye_risk.cost_model import TradeCostInputs


NOW = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)


def _inputs(**overrides):
    values = {
        "symbol": "EURUSD",
        "direction": "BUY",
        "account_currency": "USD",
        "tick_value_currency": "USD",
        "commission_currency": "USD",
        "swap_currency": "USD",
        "entry_price": Decimal("1.1"),
        "stop_price": Decimal("1.09"),
        "target_price": Decimal("1.12"),
        "volume_lots": Decimal("0.1"),
        "point_size": Decimal("0.00001"),
        "tick_size": Decimal("0.00001"),
        "tick_value_loss_per_lot": Decimal("1"),
        "spread_points": 2,
        "max_spread_points": 10,
        "commission_per_lot_round_turn": Decimal("7"),
        "slippage_points_per_side": Decimal("1"),
        "swap_cost_total": Decimal("0"),
        "estimated_latency_ms": 100,
        "max_latency_ms": 500,
        "quote_age_ms": 100,
        "max_quote_age_ms": 1000,
        "session_allowed": None,
        "news_blackout_active": None,
        "minimum_net_reward_to_risk": Decimal("1.5"),
    }
    values.update(overrides)
    return TradeCostInputs(**values)


def _profile(**overrides):
    values = {
        "broker_server": "JustMarkets-Demo",
        "account_currency": "USD",
        "profile_version": "jm-demo-v1",
        "calibrated_at_utc": NOW - timedelta(hours=1),
        "expires_at_utc": NOW + timedelta(hours=12),
        "source_ids": ("broker-spec-export-2026-12-26",),
        "source_sha256": "a" * 64,
        "inputs": _inputs(),
    }
    values.update(overrides)
    return BrokerCostProfile(**values)


def _calendar(**overrides):
    values = {
        "broker_server": "JustMarkets-Demo",
        "calendar_version": "jm-calendar-v1",
        "valid_from_utc": NOW - timedelta(days=1),
        "expires_at_utc": NOW + timedelta(days=1),
        "source_ids": ("broker-session-export-2026-12",),
        "source_sha256": "b" * 64,
        "weekly_windows": (WeeklySessionWindow(NOW.weekday(), 0, 1440),),
    }
    values.update(overrides)
    return BrokerSessionCalendar(**values)


def test_cost_profile_is_bound_to_source_currency_and_freshness():
    profile = _profile()
    registry = BrokerEvidenceRegistry("JustMarkets-Demo", (profile,), _calendar())
    assert registry.cost_profile("EURUSD", "USD", NOW) == profile
    assert registry.cost_profile("EURUSD", "EUR", NOW) is None
    assert registry.cost_profile("EURUSD", "USD", NOW + timedelta(days=1)) is None


def test_cost_profile_rejects_missing_or_invalid_provenance():
    with pytest.raises(ValueError, match="source IDs"):
        _profile(source_ids=())
    with pytest.raises(ValueError, match="SHA-256"):
        _profile(source_sha256="not-a-hash")


def test_cost_profile_rejects_caller_owned_session_and_news_flags():
    with pytest.raises(ValueError, match="session_allowed"):
        _profile(inputs=_inputs(session_allowed=True))
    with pytest.raises(ValueError, match="news blackout"):
        _profile(inputs=_inputs(news_blackout_active=False))


def test_cost_profile_rejects_expired_or_non_utc_evidence():
    expired = _profile(expires_at_utc=NOW - timedelta(minutes=1))
    assert not expired.is_fresh(NOW)
    with pytest.raises(ValueError, match="expiry"):
        _profile(expires_at_utc=NOW - timedelta(hours=2))
    with pytest.raises(ValueError, match="UTC"):
        _profile(calibrated_at_utc=datetime(2026, 12, 26, 9, 0))


def test_session_calendar_returns_unknown_outside_validity():
    calendar = _calendar()
    assert calendar.session_allowed(NOW) is True
    assert calendar.session_allowed(NOW + timedelta(days=2)) is None


def test_session_calendar_honors_holidays_and_closed_windows():
    holiday_calendar = _calendar(holidays_utc=(NOW.date(),))
    assert holiday_calendar.session_allowed(NOW) is False
    closed_calendar = _calendar(weekly_windows=())
    assert closed_calendar.session_allowed(NOW) is False


def test_session_calendar_rejects_duplicate_windows_and_invalid_minutes():
    window = WeeklySessionWindow(NOW.weekday(), 0, 600)
    with pytest.raises(ValueError, match="duplicate"):
        _calendar(weekly_windows=(window, window))
    with pytest.raises(ValueError, match="interval"):
        WeeklySessionWindow(0, 800, 700)


def test_registry_rejects_cross_broker_evidence_and_duplicate_symbols():
    with pytest.raises(ValueError, match="broker server mismatch"):
        BrokerEvidenceRegistry("Other", (_profile(),), _calendar())
    with pytest.raises(ValueError, match="unique"):
        BrokerEvidenceRegistry("JustMarkets-Demo", (_profile(), _profile()), _calendar())



def test_pinned_registry_loader_round_trips_and_rejects_tampering(tmp_path: Path):
    profile = _profile()
    calendar = _calendar()
    payload = {
        "broker_server": "JustMarkets-Demo",
        "cost_profiles": [
            {
                "broker_server": profile.broker_server,
                "account_currency": profile.account_currency,
                "profile_version": profile.profile_version,
                "calibrated_at_utc": profile.calibrated_at_utc.isoformat(),
                "expires_at_utc": profile.expires_at_utc.isoformat(),
                "source_ids": list(profile.source_ids),
                "source_sha256": profile.source_sha256,
                "inputs": asdict(profile.inputs),
            }
        ],
        "session_calendar": {
            "broker_server": calendar.broker_server,
            "calendar_version": calendar.calendar_version,
            "valid_from_utc": calendar.valid_from_utc.isoformat(),
            "expires_at_utc": calendar.expires_at_utc.isoformat(),
            "source_ids": list(calendar.source_ids),
            "source_sha256": calendar.source_sha256,
            "weekly_windows": [asdict(item) for item in calendar.weekly_windows],
            "holidays_utc": [item.isoformat() for item in calendar.holidays_utc],
        },
    }
    raw = json.dumps(payload, default=str, sort_keys=True).encode("utf-8")
    registry_path = tmp_path / "broker-evidence.json"
    registry_path.write_bytes(raw)
    expected_hash = hashlib.sha256(raw).hexdigest()

    registry = load_broker_evidence_registry(registry_path, expected_hash)

    assert registry.broker_server == "JustMarkets-Demo"
    assert registry.cost_profile("EURUSD", "USD", NOW) is not None
    assert registry.session_calendar.session_allowed(NOW) is True

    with pytest.raises(ValueError, match="FILE_HASH_MISMATCH"):
        load_broker_evidence_registry(registry_path, "0" * 64)
    registry_path.write_bytes(raw + b" ")
    with pytest.raises(ValueError, match="FILE_HASH_MISMATCH"):
        load_broker_evidence_registry(registry_path, expected_hash)


def test_pinned_registry_loader_rejects_naive_timestamps_and_unknown_fields(tmp_path: Path):
    payload = {
        "broker_server": "JustMarkets-Demo",
        "cost_profiles": [],
        "session_calendar": {
            "broker_server": "JustMarkets-Demo",
            "calendar_version": "calendar-v1",
            "valid_from_utc": "2026-12-25T00:00:00",
            "expires_at_utc": "2026-12-27T00:00:00Z",
            "source_ids": ["calendar-export"],
            "source_sha256": "b" * 64,
            "weekly_windows": [],
            "holidays_utc": [],
        },
    }
    raw = json.dumps(payload).encode("utf-8")
    path = tmp_path / "invalid-registry.json"
    path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    with pytest.raises(ValueError, match="UTC"):
        load_broker_evidence_registry(path, digest)
