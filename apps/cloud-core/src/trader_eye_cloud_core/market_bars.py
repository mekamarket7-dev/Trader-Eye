"""Authenticated and strictly validated OHLC bar batch ingestion."""
from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_cloud_core.ingestion import (
    AgentAuthHeaders,
    AgentAuthenticationError,
    AgentKeyring,
    CloudIngestionService,
)


class MarketBarsRepository(Protocol):
    def sync_market_bars(
        self, *, account_login: int, broker_server: str, account_currency: str,
        agent_id: str, request_sequence: int, bars: tuple[OHLCBar, ...],
    ) -> dict[str, int]: ...


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 string")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    from datetime import timezone
    if result.utcoffset() != timezone.utc.utcoffset(result):
        raise ValueError(f"{field} must be normalized to UTC")
    return result


def _decimal(value: object, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except Exception as exc:
        raise ValueError(f"{field} must be a decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


class CloudMarketBarsIngestionService:
    MAX_BARS_PER_BATCH = 5000

    def __init__(
        self,
        repository: MarketBarsRepository,
        keyring: AgentKeyring,
        authenticator: CloudIngestionService,
    ) -> None:
        self._repository = repository
        self._keyring = keyring
        self._authenticator = authenticator

    def ingest_raw(
        self, *, headers: AgentAuthHeaders, raw_body: bytes, now_epoch: int | None = None,
    ) -> dict[str, int]:
        self._authenticator.verify_request(
            headers=headers, raw_body=raw_body, now_epoch=now_epoch
        )
        payload = json.loads(raw_body)
        if not isinstance(payload, dict) or set(payload) != {"account", "bars"}:
            raise ValueError("market bar batch fields do not match the contract")
        account = payload["account"]
        if not isinstance(account, dict) or set(account) != {"login", "server", "currency"}:
            raise ValueError("market bar account identity is invalid")
        credential = self._keyring.get(headers.agent_id)
        if credential is None:
            raise AgentAuthenticationError("unknown agent")
        if (
            type(account["login"]) is not int
            or account["login"] != credential.account_login
            or account["server"] != credential.broker_server
            or not isinstance(account["currency"], str)
            or account["currency"].upper() != credential.account_currency.upper()
        ):
            raise AgentAuthenticationError("agent is not authorized for this broker account")
        raw_bars = payload["bars"]
        if not isinstance(raw_bars, list) or not raw_bars or len(raw_bars) > self.MAX_BARS_PER_BATCH:
            raise ValueError("market bar batch must contain 1..5000 bars")
        required = {
            "symbol", "timeframe", "open_time_utc", "open", "high", "low", "close",
            "tick_volume", "spread_points", "real_volume", "captured_at_utc",
        }
        bars: list[OHLCBar] = []
        seen: set[tuple[str, str, datetime]] = set()
        for item in raw_bars:
            if not isinstance(item, dict) or set(item) not in (required, required | {"source"}):
                raise ValueError("market bar fields do not match the contract")
            bar = OHLCBar(
                symbol=str(item["symbol"]),
                timeframe=BarTimeframe(str(item["timeframe"])),
                open_time_utc=_timestamp(item["open_time_utc"], "open_time_utc"),
                open=_decimal(item["open"], "open"),
                high=_decimal(item["high"], "high"),
                low=_decimal(item["low"], "low"),
                close=_decimal(item["close"], "close"),
                tick_volume=item["tick_volume"],
                spread_points=item["spread_points"],
                real_volume=item["real_volume"],
                captured_at_utc=_timestamp(item["captured_at_utc"], "captured_at_utc"),
                source=str(item.get("source", "MT5")),
            )
            if not bar.is_closed_at_capture:
                raise ValueError("forming or incomplete OHLC bars cannot be ingested")
            identity = (bar.symbol, bar.timeframe.value, bar.open_time_utc)
            if identity in seen:
                raise ValueError("duplicate bar identity in market bar batch")
            seen.add(identity)
            bars.append(bar)
        return self._repository.sync_market_bars(
            account_login=credential.account_login,
            broker_server=credential.broker_server,
            account_currency=credential.account_currency,
            agent_id=headers.agent_id,
            request_sequence=headers.sequence,
            bars=tuple(bars),
        )
