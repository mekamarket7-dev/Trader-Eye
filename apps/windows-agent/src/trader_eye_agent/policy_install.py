"""Install a trusted Ed25519-signed risk policy envelope from a local file."""
from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import sys
from pathlib import Path

from trader_eye_agent.local_state.policy_cache import LocalPolicyCache, PolicyCacheError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("envelope", type=Path, help="JSON file containing the signed policy envelope")
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path(os.getenv("TRADER_EYE_POLICY_CACHE", "runtime/risk-policy.json")),
        help="destination for the verified local policy cache",
    )
    args = parser.parse_args(argv)

    raw_key = os.getenv("TRADER_EYE_POLICY_VERIFY_KEY_B64", "").strip()
    if not raw_key:
        print("TRADER_EYE_POLICY_VERIFY_KEY_B64 is required.", file=sys.stderr)
        return 2
    try:
        public_key = base64.b64decode(raw_key, validate=True)
        if len(public_key) != 32:
            raise ValueError("Ed25519 public verification key must contain exactly 32 bytes")
        envelope = json.loads(args.envelope.read_text(encoding="utf-8"))
        if not isinstance(envelope, dict):
            raise ValueError("policy envelope root must be a JSON object")
        policy = LocalPolicyCache(args.cache, public_key).install(envelope)
    except (OSError, ValueError, binascii.Error, PolicyCacheError) as exc:
        print(f"Policy installation rejected: {exc}", file=sys.stderr)
        return 3

    print(
        f"Installed policy {policy.policy_id} version {policy.version}; "
        f"expires {policy.expires_at_utc.isoformat()}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
