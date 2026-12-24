"""Issue a new signed policy version to enable or disable the emergency kill switch.

Run this only in the trusted offline policy-issuer environment. The private key
is read from TRADER_EYE_POLICY_PRIVATE_KEY_B64 and is never written to disk.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from dataclasses import replace
from pathlib import Path

from trader_eye_risk.policy import RiskPolicy, sign_policy


def build_updated_policy(
    payload: dict[str, object],
    *,
    version: int,
    expires_at_utc: datetime,
    enabled: bool,
    now_utc: datetime | None = None,
) -> RiskPolicy:
    """Create a strictly newer account-bound policy version."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() != timezone.utc.utcoffset(now):
        raise ValueError("now_utc must be normalized to UTC")
    if expires_at_utc.tzinfo is None or expires_at_utc.utcoffset() != timezone.utc.utcoffset(expires_at_utc):
        raise ValueError("expires_at_utc must be normalized to UTC")
    if expires_at_utc <= now:
        raise ValueError("new policy expiry must be in the future")
    current = RiskPolicy.from_payload(payload)  # validates the complete source policy
    if type(version) is not int or version <= current.version:
        raise ValueError("new policy version must be greater than the current version")
    return replace(
        current,
        version=version,
        issued_at_utc=now,
        expires_at_utc=expires_at_utc,
        kill_switch=enabled,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policy_json", type=Path, help="current unsigned RiskPolicy payload")
    parser.add_argument("output", type=Path, help="destination signed policy envelope")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--enable", action="store_true", help="activate the emergency new-trade kill switch")
    action.add_argument("--disable", action="store_true", help="resume eligibility; explicit confirmation required")
    parser.add_argument("--version", type=int, required=True, help="strictly increasing policy version")
    parser.add_argument("--expires-at-utc", required=True, help="new ISO-8601 UTC expiry")
    parser.add_argument("--confirm-resume", help="must equal RESUME_TRADING to disable the kill switch")
    parser.add_argument("--force", action="store_true", help="replace an existing output file")
    args = parser.parse_args(argv)

    if args.disable and args.confirm_resume != "RESUME_TRADING":
        print("Disabling the kill switch requires --confirm-resume RESUME_TRADING.", file=sys.stderr)
        return 2

    raw_private_key = os.getenv("TRADER_EYE_POLICY_PRIVATE_KEY_B64", "").strip()
    if not raw_private_key:
        print("TRADER_EYE_POLICY_PRIVATE_KEY_B64 is required in the trusted issuer environment.", file=sys.stderr)
        return 2

    temporary: str | None = None
    try:
        private_key = base64.b64decode(raw_private_key, validate=True)
        if len(private_key) != 32:
            raise ValueError("Ed25519 private key must contain exactly 32 bytes")
        raw_expiry = args.expires_at_utc.replace("Z", "+00:00")
        expiry = datetime.fromisoformat(raw_expiry)
        payload = json.loads(args.policy_json.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("policy JSON root must be an object")
        policy = build_updated_policy(
            payload,
            version=args.version,
            expires_at_utc=expiry,
            enabled=args.enable,
        )
        envelope = sign_policy(policy, private_key)
        if args.policy_json.resolve() == args.output.resolve():
            raise ValueError("source policy and signed output must be different files")
        if args.output.exists() and not args.force:
            raise FileExistsError("output exists; pass --force to replace it")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{args.output.name}.", dir=args.output.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(envelope, stream, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, args.output)
        temporary = None
        try:
            os.chmod(args.output, 0o600)
        except OSError:
            pass
    except (OSError, ValueError, binascii.Error, TypeError) as exc:
        print(f"Kill-switch policy operation failed: {exc}", file=sys.stderr)
        return 3
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)

    state = "ENABLED" if policy.kill_switch else "DISABLED"
    print(
        f"Signed policy {policy.policy_id} version {policy.version}; "
        f"kill_switch={state}; expires {policy.expires_at_utc.isoformat()}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
