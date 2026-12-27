"""Windows Credential Manager access for Trader Eye Agent credentials."""
from __future__ import annotations

import argparse
import base64
import binascii
import getpass
import os
import sys
from typing import Any

_SERVICE_NAME = "TraderEye"
_ALLOWED_TARGETS = frozenset({"cloud-agent-hmac", "finnhub-economic-calendar"})


def validate_cloud_hmac_secret(encoded: str) -> bytes:
    try:
        secret = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Cloud Agent HMAC secret must be valid base64") from exc
    if len(secret) < 32:
        raise ValueError("Cloud Agent HMAC secret must decode to at least 32 bytes")
    return secret


def _windows_keyring() -> Any:
    if os.name != "nt":
        raise RuntimeError("Windows Credential Manager is available only on Windows")
    try:
        import keyring  # type: ignore[import-not-found]
        from keyring.backends.Windows import WinVaultKeyring  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("Install the windows-secrets extra to use Windows Credential Manager") from exc
    backend = WinVaultKeyring()
    keyring.set_keyring(backend)
    if not isinstance(keyring.get_keyring(), WinVaultKeyring):
        raise RuntimeError("Windows Credential Manager backend could not be selected safely")
    return keyring


def get_secret(target: str) -> str | None:
    if target not in _ALLOWED_TARGETS:
        raise ValueError("unsupported credential target")
    value = _windows_keyring().get_password(_SERVICE_NAME, target)
    return value if isinstance(value, str) else None


def set_secret(target: str, value: str) -> None:
    if target not in _ALLOWED_TARGETS:
        raise ValueError("unsupported credential target")
    if target == "cloud-agent-hmac":
        validate_cloud_hmac_secret(value)
    _windows_keyring().set_password(_SERVICE_NAME, target, value)


def delete_secret(target: str) -> None:
    if target not in _ALLOWED_TARGETS:
        raise ValueError("unsupported credential target")
    keyring = _windows_keyring()
    try:
        keyring.delete_password(_SERVICE_NAME, target)
    except keyring.errors.PasswordDeleteError:
        return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("set", "delete"))
    parser.add_argument("target", choices=tuple(sorted(_ALLOWED_TARGETS)))
    args = parser.parse_args(argv)
    try:
        if args.action == "delete":
            delete_secret(args.target)
            print(f"Deleted {args.target} from Windows Credential Manager.")
            return 0
        prompt = (
            "Cloud Agent HMAC key (base64): "
            if args.target == "cloud-agent-hmac"
            else "Finnhub economic calendar API token: "
        )
        value = getpass.getpass(prompt)
        confirmation = getpass.getpass("Confirm Cloud Agent HMAC key: ")
        if value != confirmation:
            raise ValueError("credential confirmation did not match")
        set_secret(args.target, value)
        print(f"Stored {args.target} in Windows Credential Manager for the current user.")
        return 0
    except Exception as exc:
        print(f"Credential operation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
