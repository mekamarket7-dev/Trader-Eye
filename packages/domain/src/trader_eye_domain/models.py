"""Validated, dependency-free canonical trading snapshots."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum


def require_aware_utc(value: datetime, field_name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field_name} must be normalized to UTC")


def require_non_negative(value: Decimal, field_name: str) -> None:
    if not value.is_finite() or value < 0:
        raise ValueError(f"{field_name} must be a finite non-negative Decimal")


def require_positive(value: Decimal, field_name: str) -> None:
    if not value.is_finite() or value <= 0:
        raise ValueError(f"{field_name} must be a finite positive Decimal")


class OperatingMode(StrEnum):
    READ_ONLY = "READ_ONLY"
    ANALYSIS = "ANALYSIS"
    DEMO_SUPERVISED = "DEMO_SUPERVISED"
    DEMO_AUTONOMOUS = "DEMO_AUTONOMOUS"
    LIMITED_LIVE = "LIMITED_LIVE"


class SystemState(StrEnum):
    STARTING = "STARTING"
    CONNECTING = "CONNECTING"
    SNAPSHOTTING = "SNAPSHOTTING"
    READY_READ_ONLY = "READY_READ_ONLY"
    MT5_DISCONNECTED = "MT5_DISCONNECTED"
    STATE_UNKNOWN = "STATE_UNKNOWN"
    SAFE_HOLD = "SAFE_HOLD"
    STOPPED = "STOPPED"


@dataclass(frozen=True, slots=True)
class AccountSnapshot:
    login: int
    server: str
    currency: str
    balance: Decimal
    equity: Decimal
    margin: Decimal
    margin_free: Decimal
    leverage: int
    captured_at_utc: datetime

    def __post_init__(self) -> None:
        if self.login <= 0 or not self.server.strip() or not self.currency.strip():
            raise ValueError("account identity fields are invalid")
        for name in ("balance", "equity", "margin", "margin_free"):
            require_non_negative(getattr(self, name), name)
        if self.leverage <= 0:
            raise ValueError("leverage must be positive")
        require_aware_utc(self.captured_at_utc, "captured_at_utc")


@dataclass(frozen=True, slots=True)
class SymbolSpec:
    symbol: str
    digits: int
    point: Decimal
    tick_size: Decimal
    # Loss-side tick value in the account deposit currency; zero means unavailable.
    tick_value: Decimal
    contract_size: Decimal
    volume_min: Decimal
    volume_max: Decimal
    volume_step: Decimal
    trade_mode: int
    captured_at_utc: datetime

    def __post_init__(self) -> None:
        if not self.symbol.strip() or self.digits < 0:
            raise ValueError("symbol identity or digits are invalid")
        for name in ("point", "tick_size", "volume_min", "volume_max", "volume_step"):
            require_positive(getattr(self, name), name)
        for name in ("tick_value", "contract_size"):
            require_non_negative(getattr(self, name), name)
        if self.volume_min > self.volume_max or self.volume_step > self.volume_max:
            raise ValueError("volume limits are inconsistent")
        require_aware_utc(self.captured_at_utc, "captured_at_utc")


@dataclass(frozen=True, slots=True)
class QuoteSnapshot:
    symbol: str
    bid: Decimal
    ask: Decimal
    time_msc: int
    captured_at_utc: datetime

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("quote symbol is required")
        require_positive(self.bid, "bid")
        require_positive(self.ask, "ask")
        if self.ask < self.bid:
            raise ValueError("ask cannot be lower than bid")
        if self.time_msc <= 0:
            raise ValueError("quote source timestamp is invalid")
        require_aware_utc(self.captured_at_utc, "captured_at_utc")


@dataclass(frozen=True, slots=True)
class PositionSnapshot:
    ticket: int
    symbol: str
    side: str
    volume: Decimal
    price_open: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    profit: Decimal
    time_utc: datetime
    position_identifier: int | None = None

    def __post_init__(self) -> None:
        if self.ticket <= 0 or not self.symbol.strip():
            raise ValueError("position identity is invalid")
        if self.position_identifier is not None and self.position_identifier <= 0:
            raise ValueError("position identifier must be positive when provided")
        if self.side not in {"BUY", "SELL"}:
            raise ValueError("position side must be BUY or SELL")
        require_positive(self.volume, "volume")
        for name in ("price_open", "stop_loss", "take_profit"):
            require_non_negative(getattr(self, name), name)
        if not self.profit.is_finite():
            raise ValueError("profit must be finite")
        require_aware_utc(self.time_utc, "time_utc")


@dataclass(frozen=True, slots=True)
class OrderSnapshot:
    ticket: int
    symbol: str
    order_type: str
    volume_initial: Decimal
    volume_current: Decimal
    price_open: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    time_setup_utc: datetime
    magic: int = 0
    comment: str = ""

    def __post_init__(self) -> None:
        if self.ticket <= 0 or not self.symbol.strip() or not self.order_type:
            raise ValueError("order identity is invalid")
        for name in ("volume_initial", "volume_current", "price_open", "stop_loss", "take_profit"):
            require_non_negative(getattr(self, name), name)
        if type(self.magic) is not int or self.magic < 0 or not isinstance(self.comment, str) or len(self.comment) > 256:
            raise ValueError("order magic/comment metadata is invalid")
        require_aware_utc(self.time_setup_utc, "time_setup_utc")
