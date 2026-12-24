
"""Create an Ed25519-signed policy envelope in a trusted issuer environment."""
from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import sys
import tempfile
from pathlib import Path

from trader_eye_risk.policy import RiskPolicy, sign_policy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policy_json", type=Path, help="JSON file containing the complete RiskPolicy payload")
    parser.add_argument("output", type=Path, help="destination signed-envelope JSON file")
    parser.add_argument("--force", action="store_true", help="replace an existing output file")
    args = parser.parse_args(argv)

    raw_private_key = os.getenv("TRADER_EYE_POLICY_PRIVATE_KEY_B64", "").strip()
    if not raw_private_key:
        print("TRADER_EYE_POLICY_PRIVATE_KEY_B64 is required in the trusted issuer environment.", file=sys.stderr)
        return 2

    temporary: str | None = None
    try:
        private_key = base64.b64decode(raw_private_key, validate=True)
        if len(private_key) != 32:
            raise ValueError("Ed25519 private key must contain exactly 32 bytes")
        payload = json.loads(args.policy_json.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("policy JSON root must be an object")
        policy = RiskPolicy.from_payload(payload)
        envelope = sign_policy(policy, private_key)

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
        print(f"Policy signing failed: {exc}", file=sys.stderr)
        return 3
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)

    print(
        f"Signed policy {policy.policy_id} version {policy.version}; "
        f"expires {policy.expires_at_utc.isoformat()}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
