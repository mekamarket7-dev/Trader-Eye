"""Versioned broker cost and UTC session evidence contracts.

Calibration values are operator-owned and source-backed. No defaults or synthetic
broker prices are embedded in this module.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Sequence

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


def _validate_sources(source_ids: Sequence[str], source_sha256: str) -> None:
    if not source_ids or any(not item.strip() for item in source_ids):
        raise ValueError("broker evidence requires non-empty source IDs")
    if len(source_ids) != len(set(source_ids)):
        raise ValueError("broker evidence source IDs must be unique")
    if not _SHA256.fullmatch(source_sha256):
        raise ValueError("broker evidence source_sha256 must be a lowercase SHA-256")


@dataclass(frozen=True, slots=True)
class BrokerCostTerms:
    """Only calibrated execution-cost terms; trade geometry comes from live inputs."""

    commission_currency: str
    swap_currency: str
    commission_per_lot_round_turn: Decimal
    slippage_points_per_side: Decimal
    swap_cost_total: Decimal
    estimated_latency_ms: int
    max_latency_ms: int
    max_quote_age_ms: int
    minimum_net_reward_to_risk: Decimal

    def __post_init__(self) -> None:
        if not self.commission_currency.strip() or not self.swap_currency.strip():
            raise ValueError("cost currencies are required")
        for name in (
            "commission_per_lot_round_turn",
            "slippage_points_per_side",
            "swap_cost_total",
            "minimum_net_reward_to_risk",
        ):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not value.is_finite():
                raise ValueError(f"{name} must be a finite Decimal")
            if value < 0 or (name == "minimum_net_reward_to_risk" and value == 0):
                raise ValueError(f"{name} is outside its permitted range")
        for name in ("estimated_latency_ms", "max_latency_ms", "max_quote_age_ms"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.max_latency_ms == 0 or self.max_quote_age_ms == 0:
            raise ValueError("latency and quote-age limits must be positive")


@dataclass(frozen=True, slots=True)
class BrokerCostProfile:
    broker_server: str
    symbol: str
    account_currency: str
    profile_version: str
    calibrated_at_utc: datetime
    expires_at_utc: datetime
    source_ids: tuple[str, ...]
    source_sha256: str
    terms: BrokerCostTerms

    def __post_init__(self) -> None:
        for name in ("broker_server", "symbol", "account_currency", "profile_version"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} is required")
        if self.symbol != self.symbol.upper():
            raise ValueError("cost profile symbol must be an uppercase broker symbol")
        _utc(self.calibrated_at_utc, "calibrated_at_utc")
        _utc(self.expires_at_utc, "expires_at_utc")
        if self.expires_at_utc <= self.calibrated_at_utc:
            raise ValueError("cost profile expiry must follow calibration")
        _validate_sources(self.source_ids, self.source_sha256)
        if (
            self.terms.commission_currency.upper() != self.account_currency.upper()
            or self.terms.swap_currency.upper() != self.account_currency.upper()
        ):
            raise ValueError("cost profile currencies must match account currency")

    def is_fresh(self, now_utc: datetime) -> bool:
        _utc(now_utc, "now_utc")
        return self.calibrated_at_utc <= now_utc < self.expires_at_utc


@dataclass(frozen=True, slots=True)
class WeeklySessionWindow:
    """A UTC weekday window; overnight sessions must be split at midnight."""

    weekday: int
    start_minute_utc: int
    end_minute_utc: int

    def __post_init__(self) -> None:
        if type(self.weekday) is not int or not 0 <= self.weekday <= 6:
            raise ValueError("weekday must be in [0, 6]")
        if (
            type(self.start_minute_utc) is not int
            or type(self.end_minute_utc) is not int
            or not 0 <= self.start_minute_utc < self.end_minute_utc <= 1440
        ):
            raise ValueError("session window must be a non-empty same-day UTC interval")


@dataclass(frozen=True, slots=True)
class BrokerSessionCalendar:
    """Versioned broker calendar with explicit validity and source provenance."""

    broker_server: str
    calendar_version: str
    valid_from_utc: datetime
    expires_at_utc: datetime
    source_ids: tuple[str, ...]
    source_sha256: str
    weekly_windows: tuple[WeeklySessionWindow, ...]
    holidays_utc: tuple[date, ...] = ()

    def __post_init__(self) -> None:
        if not self.broker_server.strip() or not self.calendar_version.strip():
            raise ValueError("broker server and calendar version are required")
        _utc(self.valid_from_utc, "valid_from_utc")
        _utc(self.expires_at_utc, "expires_at_utc")
        if self.expires_at_utc <= self.valid_from_utc:
            raise ValueError("calendar expiry must follow its validity start")
        _validate_sources(self.source_ids, self.source_sha256)
        if len(self.holidays_utc) != len(set(self.holidays_utc)):
            raise ValueError("calendar holidays must be unique")
        seen: set[tuple[int, int, int]] = set()
        for window in self.weekly_windows:
            key = (window.weekday, window.start_minute_utc, window.end_minute_utc)
            if key in seen:
                raise ValueError("duplicate broker session window")
            seen.add(key)

    def session_allowed(self, now_utc: datetime) -> bool | None:
        _utc(now_utc, "now_utc")
        if not self.valid_from_utc <= now_utc < self.expires_at_utc:
            return None
        if now_utc.date() in self.holidays_utc:
            return False
        minute = now_utc.hour * 60 + now_utc.minute
        return any(
            window.weekday == now_utc.weekday()
            and window.start_minute_utc <= minute < window.end_minute_utc
            for window in self.weekly_windows
        )


@dataclass(frozen=True, slots=True)
class BrokerEvidenceRegistry:
    """Trusted host-injected evidence for a single broker server."""

    broker_server: str
    cost_profiles: tuple[BrokerCostProfile, ...]
    session_calendar: BrokerSessionCalendar

    def __post_init__(self) -> None:
        if not self.broker_server.strip():
            raise ValueError("broker_server is required")
        if self.session_calendar.broker_server != self.broker_server:
            raise ValueError("session calendar broker server mismatch")
        symbols = [item.symbol for item in self.cost_profiles]
        if len(symbols) != len(set(symbols)):
            raise ValueError("cost profiles must be unique per exact broker symbol")
        if any(item.broker_server != self.broker_server for item in self.cost_profiles):
            raise ValueError("cost profile broker server mismatch")

    def cost_profile(
        self, symbol: str, account_currency: str, now_utc: datetime
    ) -> BrokerCostProfile | None:
        for profile in self.cost_profiles:
            if profile.symbol == symbol:
                if (
                    profile.account_currency.upper() != account_currency.upper()
                    or not profile.is_fresh(now_utc)
                ):
                    return None
                return profile
        return None


def load_broker_evidence_registry(
    path: Path, expected_sha256: str
) -> BrokerEvidenceRegistry:
    """Load an operator-reviewed registry only when its full-file hash is pinned."""
    if not _SHA256.fullmatch(expected_sha256):
        raise ValueError("BROKER_EVIDENCE_SHA256_INVALID")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("BROKER_EVIDENCE_FILE_HASH_MISMATCH")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or set(payload) != {
        "broker_server", "cost_profiles", "session_calendar"
    }:
        raise ValueError("BROKER_EVIDENCE_ROOT_FIELDS_INVALID")

    profiles: list[BrokerCostProfile] = []
    for item in payload["cost_profiles"]:
        if not isinstance(item, dict) or set(item) != {
            "broker_server", "symbol", "account_currency", "profile_version",
            "calibrated_at_utc", "expires_at_utc", "source_ids", "source_sha256", "terms",
        }:
            raise ValueError("BROKER_COST_PROFILE_FIELDS_INVALID")
        terms_data = item["terms"]
        if not isinstance(terms_data, dict) or set(terms_data) != {
            "commission_currency", "swap_currency", "commission_per_lot_round_turn",
            "slippage_points_per_side", "swap_cost_total", "estimated_latency_ms",
            "max_latency_ms", "max_quote_age_ms", "minimum_net_reward_to_risk",
        }:
            raise ValueError("BROKER_COST_TERMS_FIELDS_INVALID")
        terms = BrokerCostTerms(
            commission_currency=str(terms_data["commission_currency"]),
            swap_currency=str(terms_data["swap_currency"]),
            commission_per_lot_round_turn=Decimal(str(terms_data["commission_per_lot_round_turn"])),
            slippage_points_per_side=Decimal(str(terms_data["slippage_points_per_side"])),
            swap_cost_total=Decimal(str(terms_data["swap_cost_total"])),
            estimated_latency_ms=int(terms_data["estimated_latency_ms"]),
            max_latency_ms=int(terms_data["max_latency_ms"]),
            max_quote_age_ms=int(terms_data["max_quote_age_ms"]),
            minimum_net_reward_to_risk=Decimal(str(terms_data["minimum_net_reward_to_risk"])),
        )
        profiles.append(BrokerCostProfile(
            broker_server=str(item["broker_server"]),
            symbol=str(item["symbol"]),
            account_currency=str(item["account_currency"]),
            profile_version=str(item["profile_version"]),
            calibrated_at_utc=_parse_utc(item["calibrated_at_utc"]),
            expires_at_utc=_parse_utc(item["expires_at_utc"]),
            source_ids=tuple(item["source_ids"]),
            source_sha256=str(item["source_sha256"]),
            terms=terms,
        ))

    calendar_data = payload["session_calendar"]
    if not isinstance(calendar_data, dict) or set(calendar_data) != {
        "broker_server", "calendar_version", "valid_from_utc", "expires_at_utc",
        "source_ids", "source_sha256", "weekly_windows", "holidays_utc",
    }:
        raise ValueError("BROKER_SESSION_CALENDAR_FIELDS_INVALID")
    calendar = BrokerSessionCalendar(
        broker_server=str(calendar_data["broker_server"]),
        calendar_version=str(calendar_data["calendar_version"]),
        valid_from_utc=_parse_utc(calendar_data["valid_from_utc"]),
        expires_at_utc=_parse_utc(calendar_data["expires_at_utc"]),
        source_ids=tuple(calendar_data["source_ids"]),
        source_sha256=str(calendar_data["source_sha256"]),
        weekly_windows=tuple(
            WeeklySessionWindow(
                weekday=int(window["weekday"]),
                start_minute_utc=int(window["start_minute_utc"]),
                end_minute_utc=int(window["end_minute_utc"]),
            )
            for window in calendar_data["weekly_windows"]
        ),
        holidays_utc=tuple(
            date.fromisoformat(str(day)) for day in calendar_data["holidays_utc"]
        ),
    )
    return BrokerEvidenceRegistry(
        broker_server=str(payload["broker_server"]),
        cost_profiles=tuple(profiles),
        session_calendar=calendar,
    )


def _parse_utc(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("BROKER_EVIDENCE_TIMESTAMP_INVALID")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _utc(parsed, "broker evidence timestamp")
    return parsed
