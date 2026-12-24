"""Optional FastAPI transport for authenticated Cloud Core ingestion."""
from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from trader_eye_persistence.postgres_repository import (
    PersistenceIntegrityError,
    PostgresBrokerSnapshotRepository,
    ReplayDetected,
)

from .ingestion import (
    AgentAuthHeaders,
    AgentAuthenticationError,
    AgentKeyring,
    CloudIngestionService,
    decode_snapshot_payload,
)


def create_fastapi_app(service: CloudIngestionService) -> Any:
    try:
        from fastapi import FastAPI, HTTPException, Request  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("Install the [cloud] extra to run the HTTP ingestion API") from exc

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/internal/health/live")  # type: ignore[untyped-decorator]
    async def live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/internal/health/ready")  # type: ignore[untyped-decorator]
    async def ready() -> dict[str, str]:
        try:
            if not service.readiness():
                raise RuntimeError("database readiness check failed")
        except Exception as exc:
            raise HTTPException(status_code=503, detail="service not ready") from exc
        return {"status": "ready"}

    @app.post("/internal/v1/mt5/snapshot")  # type: ignore[untyped-decorator]
    async def ingest_snapshot(request: Request) -> dict[str, Any]:
        content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
        if content_type != "application/json":
            raise HTTPException(status_code=415, detail="application/json is required")
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > service.MAX_BODY_BYTES:
                    raise HTTPException(status_code=413, detail="request body is too large")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="invalid content-length") from exc
        raw_body = await request.body()
        if len(raw_body) > service.MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="request body is too large")
        try:
            headers = AgentAuthHeaders(
                agent_id=request.headers.get("x-trader-eye-agent-id", ""),
                timestamp_epoch=int(request.headers.get("x-trader-eye-timestamp", "")),
                nonce=request.headers.get("x-trader-eye-nonce", ""),
                sequence=int(request.headers.get("x-trader-eye-sequence", "")),
                signature=request.headers.get("x-trader-eye-signature", ""),
            )
            decoded = json.loads(raw_body)
            snapshot = decode_snapshot_payload(decoded)
            result = service.ingest(headers=headers, raw_body=raw_body, snapshot=snapshot)
        except AgentAuthenticationError as exc:
            raise HTTPException(status_code=401, detail="agent authentication failed") from exc
        except ReplayDetected as exc:
            raise HTTPException(status_code=409, detail="request sequence replayed or out of order") from exc
        except PersistenceIntegrityError as exc:
            raise HTTPException(status_code=409, detail="broker evidence conflicts with stored state") from exc
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(status_code=422, detail="invalid broker snapshot payload") from exc
        return asdict(result)

    return app


def create_app_from_environment() -> Any:
    """Uvicorn factory; runtime secrets must be provisioned before startup."""
    repository = PostgresBrokerSnapshotRepository()
    keyring = AgentKeyring.from_environment()
    service = CloudIngestionService(repository, keyring)
    return create_fastapi_app(service)
