"""Canonical event envelope with deterministic serialization."""

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class EventEnvelope:
    message_id: UUID
    event_type: str
    schema_version: str
    created_at_utc: datetime
    source: str
    correlation_id: UUID
    payload: dict[str, Any]

    def __post_init__(self) -> None:
        if self.created_at_utc.tzinfo is None or self.created_at_utc.utcoffset() is None:
            raise ValueError("created_at_utc must be timezone-aware")
        if self.created_at_utc.utcoffset() != timezone.utc.utcoffset(self.created_at_utc):
            raise ValueError("created_at_utc must be UTC")
        for name in ("event_type", "schema_version", "source"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} must not be empty")

    def canonical_json(self) -> str:
        return json.dumps(
            {
                "message_id": str(self.message_id),
                "event_type": self.event_type,
                "schema_version": self.schema_version,
                "created_at_utc": self.created_at_utc.isoformat(),
                "source": self.source,
                "correlation_id": str(self.correlation_id),
                "payload": self.payload,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
