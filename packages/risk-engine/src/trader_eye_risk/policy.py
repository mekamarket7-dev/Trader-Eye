"""Validated risk policies with asymmetric Ed25519 signatures.

The signing private key belongs only to a trusted policy issuer. Windows Agents
receive the public verification key and cannot forge or loosen their own policy.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any


def _decimal(value: Any, field: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except Exception as exc:
        raise ValueError(f"{field} must be a decimal") from exc
    if not parsed.is_finite():
        raise ValueError(f"{field} must be finite")
    return parsed


def _utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


@dataclass(frozen=True, slots=True)
class RiskPolicy:
    policy_id: str
    version: int
    account_login: int
    broker_server: str
    issued_at_utc: datetime
    expires_at_utc: datetime
    allowed_symbols: tuple[str, ...]
    risk_per_trade_fraction: Decimal
    max_daily_loss_fraction: Decimal
    max_drawdown_fraction: Decimal
    max_spread_points: Decimal
    max_margin_utilization_fraction: Decimal
    max_total_open_risk_fraction: Decimal
    max_symbol_open_risk_fraction: Decimal
    max_open_positions: int
    kill_switch: bool = False

    def __post_init__(self) -> None:
        if not self.policy_id.strip() or self.version <= 0:
            raise ValueError("policy identity and positive version are required")
        if self.account_login <= 0 or not self.broker_server.strip():
            raise ValueError("policy must be bound to an account and broker server")
        _utc(self.issued_at_utc, "issued_at_utc")
        _utc(self.expires_at_utc, "expires_at_utc")
        if self.expires_at_utc <= self.issued_at_utc:
            raise ValueError("policy expiry must follow issue time")
        if (
            not self.allowed_symbols
            or any(not item.strip() for item in self.allowed_symbols)
            or len(set(self.allowed_symbols)) != len(self.allowed_symbols)
        ):
            raise ValueError("allowed_symbols must be non-empty and unique")
        for name in (
            "risk_per_trade_fraction", "max_daily_loss_fraction",
            "max_drawdown_fraction", "max_margin_utilization_fraction",
            "max_total_open_risk_fraction", "max_symbol_open_risk_fraction",
        ):
            value = getattr(self, name)
            if not value.is_finite() or value <= 0 or value > 1:
                raise ValueError(f"{name} must be in (0, 1]")
        if self.max_total_open_risk_fraction < self.risk_per_trade_fraction:
            raise ValueError("max_total_open_risk_fraction cannot be below risk_per_trade_fraction")
        if self.max_symbol_open_risk_fraction < self.risk_per_trade_fraction:
            raise ValueError("max_symbol_open_risk_fraction cannot be below risk_per_trade_fraction")
        if self.max_symbol_open_risk_fraction > self.max_total_open_risk_fraction:
            raise ValueError("max_symbol_open_risk_fraction cannot exceed max_total_open_risk_fraction")
        if self.max_total_open_risk_fraction > self.max_daily_loss_fraction:
            raise ValueError("max_total_open_risk_fraction cannot exceed max_daily_loss_fraction")
        if not self.max_spread_points.is_finite() or self.max_spread_points <= 0:
            raise ValueError("max_spread_points must be positive")
        if self.max_open_positions <= 0:
            raise ValueError("max_open_positions must be positive")
        if type(self.kill_switch) is not bool:
            raise ValueError("kill_switch must be a boolean")

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> RiskPolicy:
        allowed = {
            "policy_id", "version", "account_login", "broker_server",
            "issued_at_utc", "expires_at_utc", "allowed_symbols",
            "risk_per_trade_fraction", "max_daily_loss_fraction",
            "max_drawdown_fraction", "max_spread_points",
            "max_margin_utilization_fraction", "max_total_open_risk_fraction",
            "max_symbol_open_risk_fraction", "max_open_positions", "kill_switch",
        }
        if set(payload) != allowed:
            raise ValueError("policy payload fields do not match the schema")
        if type(payload["kill_switch"]) is not bool:
            raise ValueError("kill_switch must be a boolean")
        if not isinstance(payload["allowed_symbols"], list) or not all(
            isinstance(item, str) for item in payload["allowed_symbols"]
        ):
            raise ValueError("allowed_symbols must be a list of strings")
        for field in ("version", "account_login", "max_open_positions"):
            if type(payload[field]) is not int:
                raise ValueError(f"{field} must be an integer")
        return cls(
            policy_id=str(payload["policy_id"]),
            version=payload["version"],
            account_login=payload["account_login"],
            broker_server=str(payload["broker_server"]),
            issued_at_utc=datetime.fromisoformat(str(payload["issued_at_utc"])),
            expires_at_utc=datetime.fromisoformat(str(payload["expires_at_utc"])),
            allowed_symbols=tuple(item.upper() for item in payload["allowed_symbols"]),
            risk_per_trade_fraction=_decimal(payload["risk_per_trade_fraction"], "risk_per_trade_fraction"),
            max_daily_loss_fraction=_decimal(payload["max_daily_loss_fraction"], "max_daily_loss_fraction"),
            max_drawdown_fraction=_decimal(payload["max_drawdown_fraction"], "max_drawdown_fraction"),
            max_spread_points=_decimal(payload["max_spread_points"], "max_spread_points"),
            max_margin_utilization_fraction=_decimal(
                payload["max_margin_utilization_fraction"], "max_margin_utilization_fraction"
            ),
            max_total_open_risk_fraction=_decimal(
                payload["max_total_open_risk_fraction"], "max_total_open_risk_fraction"
            ),
            max_symbol_open_risk_fraction=_decimal(
                payload["max_symbol_open_risk_fraction"], "max_symbol_open_risk_fraction"
            ),
            max_open_positions=payload["max_open_positions"],
            kill_switch=payload["kill_switch"],
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "policy_id": self.policy_id, "version": self.version,
            "account_login": self.account_login, "broker_server": self.broker_server,
            "issued_at_utc": self.issued_at_utc.isoformat(),
            "expires_at_utc": self.expires_at_utc.isoformat(),
            "allowed_symbols": list(self.allowed_symbols),
            "risk_per_trade_fraction": str(self.risk_per_trade_fraction),
            "max_daily_loss_fraction": str(self.max_daily_loss_fraction),
            "max_drawdown_fraction": str(self.max_drawdown_fraction),
            "max_spread_points": str(self.max_spread_points),
            "max_margin_utilization_fraction": str(self.max_margin_utilization_fraction),
            "max_total_open_risk_fraction": str(self.max_total_open_risk_fraction),
            "max_symbol_open_risk_fraction": str(self.max_symbol_open_risk_fraction),
            "max_open_positions": self.max_open_positions,
            "kill_switch": self.kill_switch,
        }


def canonical_policy_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode()


def sign_policy(policy: RiskPolicy, private_key_bytes: bytes) -> dict[str, Any]:
    """Sign a policy with a 32-byte Ed25519 private key (trusted issuer only)."""
    if len(private_key_bytes) != 32:
        raise ValueError("Ed25519 private key must contain exactly 32 bytes")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except ImportError as exc:
        raise RuntimeError("Install the [policy] extra to sign/verify risk policies") from exc
    private_key = Ed25519PrivateKey.from_private_bytes(private_key_bytes)
    payload = policy.to_payload()
    signature = private_key.sign(canonical_policy_bytes(payload)).hex()
    return {"payload": payload, "signature": signature, "algorithm": "Ed25519"}


def verify_policy_envelope(envelope: dict[str, Any], public_key_bytes: bytes) -> RiskPolicy:
    """Verify a signed policy using only the 32-byte Ed25519 public key."""
    if set(envelope) != {"payload", "signature", "algorithm"}:
        raise ValueError("invalid policy envelope schema")
    if envelope["algorithm"] != "Ed25519":
        raise ValueError("unsupported policy signature algorithm")
    if len(public_key_bytes) != 32:
        raise ValueError("Ed25519 public key must contain exactly 32 bytes")
    payload = envelope["payload"]
    signature_hex = envelope["signature"]
    if not isinstance(payload, dict) or not isinstance(signature_hex, str):
        raise ValueError("invalid policy envelope values")
    try:
        signature = bytes.fromhex(signature_hex)
    except ValueError as exc:
        raise ValueError("policy signature encoding is invalid") from exc
    if len(signature) != 64:
        raise ValueError("Ed25519 signature must contain exactly 64 bytes")
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise RuntimeError("Install the [policy] extra to sign/verify risk policies") from exc
    public_key = Ed25519PublicKey.from_public_bytes(public_key_bytes)
    try:
        public_key.verify(signature, canonical_policy_bytes(payload))
    except InvalidSignature as exc:
        raise ValueError("policy signature verification failed") from exc
    return RiskPolicy.from_payload(payload)
