"""Authenticated Cloud Core ingress for MT5 broker snapshots."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Mapping, Protocol

from trader_eye_domain.history import DealSnapshot, HistoricalOrderSnapshot
from trader_eye_domain.models import (
    AccountSnapshot,
    OrderSnapshot,
    PositionSnapshot,
    QuoteSnapshot,
    SymbolSpec,
)
from trader_eye_persistence.postgres_repository import BrokerSyncResult
from trader_eye_persistence.secrets import read_secret_setting


class AgentAuthenticationError(PermissionError):
    """Agent identity, signature or request freshness is invalid."""


class SnapshotRepository(Protocol):
    def health_check(self) -> bool: ...
    def sync_snapshot(
        self,
        *,
        account: AccountSnapshot,
        symbol_specs: Mapping[str, SymbolSpec],
        positions: tuple[PositionSnapshot, ...],
        orders: tuple[OrderSnapshot, ...],
        deals: tuple[DealSnapshot, ...],
        quotes: tuple[QuoteSnapshot, ...] = (),
        historical_orders: tuple[HistoricalOrderSnapshot, ...] = (),
        account_kind: str = "UNKNOWN",
        observed_at_utc: datetime | None = None,
        agent_id: str = "cloud-core",
        agent_version: str = "unknown",
        operating_mode: str = "READ_ONLY",
        system_state: str = "SNAPSHOTTING",
        history_complete: bool = False,
        positions_complete: bool = False,
        request_sequence: int | None = None,
        account_risk_state: Mapping[str, object] | None = None,
        account_risk_state_status: str = "SAFE_HOLD",
        account_risk_state_error: str | None = None,
    ) -> BrokerSyncResult: ...


@dataclass(frozen=True, slots=True)
class AgentAuthHeaders:
    agent_id: str
    timestamp_epoch: int
    nonce: str
    sequence: int
    signature: str


@dataclass(frozen=True, slots=True)
class BrokerSnapshotPayload:
    account: AccountSnapshot
    symbol_specs: Mapping[str, SymbolSpec]
    positions: tuple[PositionSnapshot, ...]
    orders: tuple[OrderSnapshot, ...]
    deals: tuple[DealSnapshot, ...]
    quotes: tuple[QuoteSnapshot, ...] = ()
    historical_orders: tuple[HistoricalOrderSnapshot, ...] = ()
    account_kind: str = "UNKNOWN"
    observed_at_utc: datetime | None = None
    history_complete: bool = False
    positions_complete: bool = False
    account_risk_state: Mapping[str, object] | None = None
    account_risk_state_status: str = "SAFE_HOLD"
    account_risk_state_error: str | None = None


@dataclass(frozen=True, slots=True)
class AgentCredential:
    """One agent key bound to exactly one broker account identity."""

    secret: bytes
    account_login: int
    broker_server: str
    account_currency: str

    def __post_init__(self) -> None:
        if not isinstance(self.secret, bytes) or len(self.secret) < 32:
            raise ValueError("agent HMAC key must contain at least 32 bytes")
        if type(self.account_login) is not int or self.account_login <= 0:
            raise ValueError("agent account_login must be a positive integer")
        if not self.broker_server.strip() or not self.account_currency.strip():
            raise ValueError("agent broker server and account currency are required")


class AgentKeyring:
    """In-memory credentials; each secret is bound to one broker account."""

    def __init__(self, credentials: Mapping[str, AgentCredential]) -> None:
        if not credentials:
            raise ValueError("at least one agent credential is required")
        validated: dict[str, AgentCredential] = {}
        for agent_id, credential in credentials.items():
            if not agent_id.strip() or len(agent_id) > 100:
                raise ValueError("agent_id must contain 1..100 characters")
            if not isinstance(credential, AgentCredential):
                raise ValueError("every agent must have an account-bound AgentCredential")
            validated[agent_id] = credential
        self._credentials = validated

    @classmethod
    def from_environment(cls, env: Mapping[str, str] | None = None) -> AgentKeyring:
        source = os.environ if env is None else env
        raw = read_secret_setting(
            source, "TRADER_EYE_AGENT_KEYS_JSON", "TRADER_EYE_AGENT_KEYS_JSON_FILE"
        )
        if not raw:
            raise RuntimeError("TRADER_EYE_AGENT_KEYS_JSON is not configured")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("TRADER_EYE_AGENT_KEYS_JSON must be valid JSON") from exc
        if not isinstance(parsed, dict):
            raise ValueError("agent keyring must be a JSON object")
        credentials: dict[str, AgentCredential] = {}
        for agent_id, value in parsed.items():
            if not isinstance(agent_id, str) or not isinstance(value, dict):
                raise ValueError("each agent entry must be an account-bound object")
            if set(value) != {"secret_b64", "account_login", "broker_server", "account_currency"}:
                raise ValueError("agent entry fields do not match the credential schema")
            if type(value["account_login"]) is not int:
                raise ValueError("agent account_login must be an integer")
            if not all(isinstance(value[field], str) for field in (
                "secret_b64", "broker_server", "account_currency"
            )):
                raise ValueError("agent secret, server and currency must be strings")
            try:
                secret = base64.b64decode(value["secret_b64"], validate=True)
            except ValueError as exc:
                raise ValueError(f"agent key for {agent_id!r} is not valid base64") from exc
            credentials[agent_id] = AgentCredential(
                secret=secret,
                account_login=value["account_login"],
                broker_server=value["broker_server"],
                account_currency=value["account_currency"],
            )
        return cls(credentials)

    def get(self, agent_id: str) -> AgentCredential | None:
        return self._credentials.get(agent_id)

class CloudIngestionService:
    """Verify signed agent requests before forwarding snapshots to persistence."""

    MAX_BODY_BYTES = 2_000_000
    NONCE_PATTERN = re.compile(r"^[A-Fa-f0-9]{32,128}$")
    SIGNATURE_PATTERN = re.compile(r"^[A-Fa-f0-9]{64}$")

    def __init__(
        self,
        repository: SnapshotRepository,
        keyring: AgentKeyring,
        *,
        max_clock_skew_seconds: int = 30,
    ) -> None:
        if max_clock_skew_seconds <= 0:
            raise ValueError("max_clock_skew_seconds must be positive")
        self._repository = repository
        self._keyring = keyring
        self._clock_skew = max_clock_skew_seconds

    def readiness(self) -> bool:
        """Return true only when the configured repository confirms DB connectivity."""
        checker = getattr(self._repository, "health_check", None)
        if not callable(checker):
            return False
        return checker() is True

    def verify_request(
        self,
        *,
        headers: AgentAuthHeaders,
        raw_body: bytes,
        now_epoch: int | None = None,
    ) -> None:
        if not headers.agent_id.strip() or len(headers.agent_id) > 100:
            raise AgentAuthenticationError("invalid agent identity")
        if type(headers.timestamp_epoch) is not int or type(headers.sequence) is not int:
            raise AgentAuthenticationError("timestamp and sequence must be integers")
        if headers.sequence <= 0:
            raise AgentAuthenticationError("request sequence must be positive")
        if not self.NONCE_PATTERN.fullmatch(headers.nonce):
            raise AgentAuthenticationError("request nonce format is invalid")
        if not self.SIGNATURE_PATTERN.fullmatch(headers.signature):
            raise AgentAuthenticationError("request signature format is invalid")
        if not raw_body or len(raw_body) > self.MAX_BODY_BYTES:
            raise AgentAuthenticationError("request body is empty or exceeds the size limit")
        current = int(time.time()) if now_epoch is None else now_epoch
        if abs(current - headers.timestamp_epoch) > self._clock_skew:
            raise AgentAuthenticationError("request timestamp is outside the allowed clock window")
        credential = self._keyring.get(headers.agent_id)
        if credential is None:
            raise AgentAuthenticationError("unknown agent")
        body_hash = hashlib.sha256(raw_body).hexdigest()
        message = (
            f"{headers.agent_id}\n{headers.timestamp_epoch}\n{headers.nonce}\n"
            f"{headers.sequence}\n{body_hash}"
        ).encode("utf-8")
        expected = hmac.new(credential.secret, message, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, headers.signature.lower()):
            raise AgentAuthenticationError("request signature verification failed")

    def ingest(
        self,
        *,
        headers: AgentAuthHeaders,
        raw_body: bytes,
        snapshot: BrokerSnapshotPayload,
        now_epoch: int | None = None,
    ) -> BrokerSyncResult:
        self.verify_request(headers=headers, raw_body=raw_body, now_epoch=now_epoch)
        credential = self._keyring.get(headers.agent_id)
        if credential is None:
            raise AgentAuthenticationError("unknown agent")
        if (
            snapshot.account.login != credential.account_login
            or snapshot.account.server != credential.broker_server
            or snapshot.account.currency.upper() != credential.account_currency.upper()
        ):
            raise AgentAuthenticationError("agent is not authorized for this broker account")
        return self._persist_authorized_snapshot(headers=headers, snapshot=snapshot)

    def ingest_raw(
        self,
        *,
        headers: AgentAuthHeaders,
        raw_body: bytes,
        now_epoch: int | None = None,
    ) -> BrokerSyncResult:
        """Authenticate bounded raw bytes before parsing untrusted JSON."""
        self.verify_request(headers=headers, raw_body=raw_body, now_epoch=now_epoch)
        decoded = json.loads(raw_body)
        snapshot = decode_snapshot_payload(decoded)
        return self._persist_authorized_snapshot(headers=headers, snapshot=snapshot)

    def _persist_authorized_snapshot(
        self,
        *,
        headers: AgentAuthHeaders,
        snapshot: BrokerSnapshotPayload,
    ) -> BrokerSyncResult:
        credential = self._keyring.get(headers.agent_id)
        if credential is None:
            raise AgentAuthenticationError("unknown agent")
        if (
            snapshot.account.login != credential.account_login
            or snapshot.account.server != credential.broker_server
            or snapshot.account.currency.upper() != credential.account_currency.upper()
        ):
            raise AgentAuthenticationError("agent is not authorized for this broker account")
        return self._repository.sync_snapshot(
            account=snapshot.account,
            symbol_specs=snapshot.symbol_specs,
            positions=snapshot.positions,
            orders=snapshot.orders,
            deals=snapshot.deals,
            quotes=snapshot.quotes,
            historical_orders=snapshot.historical_orders,
            account_kind=snapshot.account_kind,
            observed_at_utc=snapshot.observed_at_utc,
            agent_id=headers.agent_id,
            operating_mode="READ_ONLY",
            system_state="SNAPSHOTTING",
            history_complete=snapshot.history_complete,
            positions_complete=snapshot.positions_complete,
            request_sequence=headers.sequence,
            account_risk_state=snapshot.account_risk_state,
            account_risk_state_status=snapshot.account_risk_state_status,
            account_risk_state_error=snapshot.account_risk_state_error,
        )


def sign_agent_request(
    *,
    agent_id: str,
    secret: bytes,
    timestamp_epoch: int,
    nonce: str,
    sequence: int,
    raw_body: bytes,
) -> AgentAuthHeaders:
    """Reference signer used by the Windows Agent and deterministic tests."""
    body_hash = hashlib.sha256(raw_body).hexdigest()
    message = f"{agent_id}\n{timestamp_epoch}\n{nonce}\n{sequence}\n{body_hash}".encode()
    signature = hmac.new(secret, message, hashlib.sha256).hexdigest()
    return AgentAuthHeaders(agent_id, timestamp_epoch, nonce, sequence, signature)


def _decimal(value: object, field: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except Exception as exc:
        raise ValueError(f"{field} must be a decimal string or number") from exc
    if not parsed.is_finite():
        raise ValueError(f"{field} must be finite")
    return parsed


def _datetime(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 string")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc


def decode_snapshot_payload(payload: object) -> BrokerSnapshotPayload:
    """Decode a strict JSON object into validated domain snapshots."""
    if not isinstance(payload, dict):
        raise ValueError("snapshot body must be a JSON object")
    expected = {
        "account", "symbol_specs", "positions", "orders", "deals", "quotes",
        "historical_orders", "account_kind", "observed_at_utc", "history_complete",
        "positions_complete",
    }
    optional = {"account_risk_state", "account_risk_state_status", "account_risk_state_error"}
    if not expected.issubset(payload) or set(payload) - expected - optional:
        raise ValueError("snapshot payload fields do not match the contract")
    a = payload["account"]
    if not isinstance(a, dict):
        raise ValueError("account must be an object")
    account = AccountSnapshot(
        login=int(a["login"]), server=str(a["server"]), currency=str(a["currency"]),
        balance=_decimal(a["balance"], "balance"), equity=_decimal(a["equity"], "equity"),
        margin=_decimal(a["margin"], "margin"), margin_free=_decimal(a["margin_free"], "margin_free"),
        leverage=int(a["leverage"]), captured_at_utc=_datetime(a["captured_at_utc"], "captured_at_utc"),
    )
    specs: dict[str, SymbolSpec] = {}
    for item in payload["symbol_specs"]:
        spec = SymbolSpec(
            symbol=str(item["symbol"]), digits=int(item["digits"]),
            point=_decimal(item["point"], "point"), tick_size=_decimal(item["tick_size"], "tick_size"),
            tick_value=_decimal(item["tick_value"], "tick_value"),
            contract_size=_decimal(item["contract_size"], "contract_size"),
            volume_min=_decimal(item["volume_min"], "volume_min"),
            volume_max=_decimal(item["volume_max"], "volume_max"),
            volume_step=_decimal(item["volume_step"], "volume_step"),
            trade_mode=int(item["trade_mode"]),
            captured_at_utc=_datetime(item["captured_at_utc"], "spec.captured_at_utc"),
        )
        if spec.symbol in specs:
            raise ValueError("duplicate symbol specification")
        specs[spec.symbol] = spec
    positions = tuple(PositionSnapshot(
        ticket=int(x["ticket"]), symbol=str(x["symbol"]), side=str(x["side"]),
        volume=_decimal(x["volume"], "position.volume"),
        price_open=_decimal(x["price_open"], "position.price_open"),
        stop_loss=_decimal(x["stop_loss"], "position.stop_loss"),
        take_profit=_decimal(x["take_profit"], "position.take_profit"),
        profit=_decimal(x["profit"], "position.profit"),
        time_utc=_datetime(x["time_utc"], "position.time_utc"),
        position_identifier=(
            int(x["position_identifier"]) if x.get("position_identifier") is not None else None
        ),
    ) for x in payload["positions"])
    orders = tuple(OrderSnapshot(
        ticket=int(x["ticket"]), symbol=str(x["symbol"]), order_type=str(x["order_type"]),
        volume_initial=_decimal(x["volume_initial"], "order.volume_initial"),
        volume_current=_decimal(x["volume_current"], "order.volume_current"),
        price_open=_decimal(x["price_open"], "order.price_open"),
        stop_loss=_decimal(x["stop_loss"], "order.stop_loss"),
        take_profit=_decimal(x["take_profit"], "order.take_profit"),
        time_setup_utc=_datetime(x["time_setup_utc"], "order.time_setup_utc"),
    ) for x in payload["orders"])
    deals = tuple(DealSnapshot(
        ticket=int(x["ticket"]),
        order_ticket=int(x["order_ticket"]) if x["order_ticket"] is not None else None,
        position_id=int(x["position_id"]) if x["position_id"] is not None else None,
        symbol=str(x["symbol"]), deal_type=str(x["deal_type"]), entry_type=str(x["entry_type"]),
        volume=_decimal(x["volume"], "deal.volume"), price=_decimal(x["price"], "deal.price"),
        commission=_decimal(x["commission"], "deal.commission"), swap=_decimal(x["swap"], "deal.swap"),
        profit=_decimal(x["profit"], "deal.profit"), fee=_decimal(x["fee"], "deal.fee"),
        time_utc=_datetime(x["time_utc"], "deal.time_utc"), time_msc=int(x["time_msc"]),
        magic=int(x["magic"]), reason=int(x["reason"]),
    ) for x in payload["deals"])
    quotes = tuple(QuoteSnapshot(
        symbol=str(x["symbol"]), bid=_decimal(x["bid"], "quote.bid"),
        ask=_decimal(x["ask"], "quote.ask"), time_msc=int(x["time_msc"]),
        captured_at_utc=_datetime(x["captured_at_utc"], "quote.captured_at_utc"),
    ) for x in payload["quotes"])
    historical_orders = tuple(HistoricalOrderSnapshot(
        ticket=int(x["ticket"]),
        position_id=int(x["position_id"]) if x["position_id"] is not None else None,
        symbol=str(x["symbol"]), order_type=str(x["order_type"]), state=str(x["state"]),
        volume_initial=_decimal(x["volume_initial"], "historical_order.volume_initial"),
        volume_current=_decimal(x["volume_current"], "historical_order.volume_current"),
        price_open=_decimal(x["price_open"], "historical_order.price_open"),
        price_current=_decimal(x["price_current"], "historical_order.price_current"),
        stop_loss=_decimal(x["stop_loss"], "historical_order.stop_loss"),
        take_profit=_decimal(x["take_profit"], "historical_order.take_profit"),
        setup_at_utc=_datetime(x["setup_at_utc"], "historical_order.setup_at_utc"),
        done_at_utc=_datetime(x["done_at_utc"], "historical_order.done_at_utc") if x["done_at_utc"] else None,
        setup_time_msc=int(x["setup_time_msc"]), done_time_msc=int(x["done_time_msc"]),
    ) for x in payload["historical_orders"])
    if type(payload["history_complete"]) is not bool or type(payload["positions_complete"]) is not bool:
        raise ValueError("history_complete and positions_complete must be booleans")
    risk_state = payload.get("account_risk_state")
    if risk_state is not None and not isinstance(risk_state, dict):
        raise ValueError("account_risk_state must be an object or null")
    risk_status = payload.get("account_risk_state_status", "SAFE_HOLD")
    risk_error = payload.get("account_risk_state_error")
    if risk_status not in {"READY", "SAFE_HOLD"}:
        raise ValueError("account_risk_state_status is invalid")
    if risk_error is not None and not isinstance(risk_error, str):
        raise ValueError("account_risk_state_error must be a string or null")
    if risk_state is not None and risk_state.get("status") != risk_status:
        raise ValueError("account risk state status does not match its envelope")
    if risk_state is None and risk_status == "READY":
        raise ValueError("READY account risk status requires a complete risk state")
    return BrokerSnapshotPayload(
        account=account, symbol_specs=specs, positions=positions, orders=orders, deals=deals,
        quotes=quotes, historical_orders=historical_orders,
        account_kind=str(payload["account_kind"]),
        observed_at_utc=_datetime(payload["observed_at_utc"], "observed_at_utc") if payload["observed_at_utc"] else None,
        history_complete=payload["history_complete"], positions_complete=payload["positions_complete"],
        account_risk_state=risk_state,
        account_risk_state_status=risk_status,
        account_risk_state_error=risk_error,
    )
