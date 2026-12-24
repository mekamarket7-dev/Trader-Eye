"""Atomic, account-bound local cache for authenticated risk policies."""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from trader_eye_risk.policy import RiskPolicy, verify_policy_envelope


class PolicyCacheError(RuntimeError):
    """Raised when no trustworthy, current cached policy is available."""


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise PolicyCacheError("clock must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise PolicyCacheError("clock must be normalized to UTC")


class LocalPolicyCache:
    def __init__(self, path: Path, verification_key: bytes) -> None:
        if len(verification_key) != 32:
            raise ValueError("policy verification key must contain exactly 32 bytes")
        self._path = path
        self._public_key = verification_key

    def install(self, envelope: dict[str, Any], now_utc: datetime | None = None) -> RiskPolicy:
        now = now_utc or datetime.now(timezone.utc)
        _require_utc(now)
        policy = verify_policy_envelope(envelope, self._public_key)
        if not policy.issued_at_utc <= now < policy.expires_at_utc:
            raise PolicyCacheError("refusing expired or not-yet-valid policy")

        # Verify the previous signature and version even when its validity window has
        # elapsed; otherwise expiry would accidentally permit a signed rollback.
        if self._path.exists():
            try:
                existing_envelope = json.loads(self._path.read_text(encoding="utf-8"))
                current = verify_policy_envelope(existing_envelope, self._public_key)
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                raise PolicyCacheError("existing policy cache is corrupt; manual recovery required") from exc
            if policy.policy_id != current.policy_id:
                raise PolicyCacheError("policy identity cannot change in-place")
            if policy.account_login != current.account_login or policy.broker_server != current.broker_server:
                raise PolicyCacheError("policy account binding cannot change in-place")
            if policy.version <= current.version:
                raise PolicyCacheError("policy rollback or duplicate version rejected")

        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode("utf-8")
        fd, temporary = tempfile.mkstemp(prefix=f".{self._path.name}.", dir=self._path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._path)
            try:
                os.chmod(self._path, 0o600)
            except OSError:
                pass
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return policy

    def load(
        self,
        now_utc: datetime | None = None,
        allow_missing: bool = False,
    ) -> RiskPolicy | None:
        now = now_utc or datetime.now(timezone.utc)
        _require_utc(now)
        if not self._path.exists():
            if allow_missing:
                return None
            raise PolicyCacheError("no cached policy; SAFE_HOLD required")
        try:
            envelope = json.loads(self._path.read_text(encoding="utf-8"))
            policy = verify_policy_envelope(envelope, self._public_key)
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise PolicyCacheError("cached policy is invalid; SAFE_HOLD required") from exc
        if not policy.issued_at_utc <= now < policy.expires_at_utc:
            raise PolicyCacheError("cached policy is expired or not yet valid; SAFE_HOLD required")
        return policy
