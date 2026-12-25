"""Optional FastAPI transport for authenticated Cloud Core ingestion."""
from __future__ import annotations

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
)
from .market_bars import CloudMarketBarsIngestionService
from trader_eye_persistence.market_bars_repository import PostgresMarketBarsRepository


def create_fastapi_app(
    service: CloudIngestionService,
    market_bars_service: CloudMarketBarsIngestionService | None = None,
) -> Any:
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
            result = service.ingest_raw(headers=headers, raw_body=raw_body)
        except AgentAuthenticationError as exc:
            raise HTTPException(status_code=401, detail="agent authentication failed") from exc
        except ReplayDetected as exc:
            raise HTTPException(status_code=409, detail="request sequence replayed or out of order") from exc
        except PersistenceIntegrityError as exc:
            raise HTTPException(status_code=409, detail="broker evidence conflicts with stored state") from exc
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(status_code=422, detail="invalid broker snapshot payload") from exc
        return asdict(result)

    @app.post("/internal/v1/mt5/bars")  # type: ignore[untyped-decorator]
    async def ingest_market_bars(request: Request) -> dict[str, Any]:
        if market_bars_service is None:
            raise HTTPException(status_code=503, detail="market bar ingestion is not configured")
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
            return market_bars_service.ingest_raw(headers=headers, raw_body=raw_body)
        except AgentAuthenticationError as exc:
            raise HTTPException(status_code=401, detail="agent authentication failed") from exc
        except ReplayDetected as exc:
            raise HTTPException(status_code=409, detail="request sequence replayed or out of order") from exc
        except PersistenceIntegrityError as exc:
            raise HTTPException(status_code=409, detail="market bar evidence conflicts with stored state") from exc
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(status_code=422, detail="invalid market bar batch") from exc

    return app


def create_app_from_environment() -> Any:
    """Uvicorn factory; runtime secrets must be provisioned before startup."""
    keyring = AgentKeyring.from_environment()
    repository = PostgresBrokerSnapshotRepository()
    bars_repository = PostgresMarketBarsRepository()
    expected_agents = set(keyring.agent_ids)
    if (
        set(repository.configured_agent_ids) != expected_agents
        or set(bars_repository.configured_agent_ids) != expected_agents
    ):
        raise RuntimeError(
            "Agent HMAC keys and dedicated PostgreSQL URLs must contain exactly the same Agent IDs"
        )
    service = CloudIngestionService(repository, keyring)
    bars_service = CloudMarketBarsIngestionService(bars_repository, keyring, service)
    return create_fastapi_app(service, bars_service)
