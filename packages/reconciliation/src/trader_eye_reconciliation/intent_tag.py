"""Deterministic, account-scoped broker intent tags for MT5 reconciliation."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BrokerIntentTag:
    magic: int
    comment: str


def build_broker_intent_tag(
    account_login: int,
    broker_server: str,
    idempotency_key: str,
) -> BrokerIntentTag:
    """Derive stable MT5 magic/comment metadata without storing another secret."""
    if type(account_login) is not int or account_login <= 0:
        raise ValueError("account_login must be a positive integer")
    if not isinstance(broker_server, str) or not broker_server.strip():
        raise ValueError("broker_server is required")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise ValueError("idempotency_key is required")
    material = (
        f"TRADER_EYE_INTENT_V1\n{account_login}\n{broker_server.strip()}\n"
        f"{idempotency_key.strip()}"
    ).encode("utf-8")
    digest = hashlib.sha256(material).digest()
    magic = int.from_bytes(digest[:8], "big") & ((1 << 63) - 1)
    if magic == 0:
        magic = 1
    comment = f"TE1-{digest[8:20].hex()}"
    return BrokerIntentTag(magic=magic, comment=comment)
