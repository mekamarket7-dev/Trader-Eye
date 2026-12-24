"""Validated historical broker order and deal records.

Timestamps are normalized to UTC. Broker tickets are scoped by account, not globally.
A deal may have an empty symbol for balance/credit/commission account operations.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal


def _utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


def _finite(value: Decimal, field: str, *, non_negative: bool = False) -> None:
    if not value.is_finite():
        raise ValueError(f"{field} must be finite")
    if non_negative and value < 0:
        raise ValueError(f"{field} must be non-negative")


@dataclass(frozen=True, slots=True)
class HistoricalOrderSnapshot:
    ticket: int
    position_id: int | None
    symbol: str
    order_type: str
    state: str
    volume_initial: Decimal
    volume_current: Decimal
    price_open: Decimal
    price_current: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    setup_at_utc: datetime
    done_at_utc: datetime | None
    setup_time_msc: int
    done_time_msc: int
    magic: int = 0
    comment: str = ""

    def __post_init__(self) -> None:
        if self.ticket <= 0 or not self.symbol.strip() or not self.order_type or not self.state:
            raise ValueError("historical order identity is invalid")
        if self.position_id is not None and self.position_id <= 0:
            raise ValueError("position_id must be positive when supplied")
        for field in (
            "volume_initial", "volume_current", "price_open", "price_current",
            "stop_loss", "take_profit",
        ):
            _finite(getattr(self, field), field, non_negative=True)
        _utc(self.setup_at_utc, "setup_at_utc")
        if self.done_at_utc is not None:
            _utc(self.done_at_utc, "done_at_utc")
        if self.setup_time_msc <= 0 or self.done_time_msc < 0:
            raise ValueError("historical order millisecond timestamps are invalid")
        if type(self.magic) is not int or self.magic < 0 or not isinstance(self.comment, str) or len(self.comment) > 256:
            raise ValueError("historical order magic/comment metadata is invalid")


@dataclass(frozen=True, slots=True)
class DealSnapshot:
    ticket: int
    order_ticket: int | None
    position_id: int | None
    symbol: str
    deal_type: str
    entry_type: str
    volume: Decimal
    price: Decimal
    commission: Decimal
    swap: Decimal
    profit: Decimal
    fee: Decimal
    time_utc: datetime
    time_msc: int
    magic: int
    reason: int

    def __post_init__(self) -> None:
        if self.ticket <= 0 or not self.deal_type or not self.entry_type:
            raise ValueError("deal identity is invalid")
        if self.position_id is not None and self.position_id <= 0:
            raise ValueError("position_id must be positive when supplied")
        if self.order_ticket is not None and self.order_ticket <= 0:
            raise ValueError("order_ticket must be positive when supplied")
        for field in ("volume", "price"):
            _finite(getattr(self, field), field, non_negative=True)
        for field in ("commission", "swap", "profit", "fee"):
            _finite(getattr(self, field), field)
        _utc(self.time_utc, "time_utc")
        if self.time_msc <= 0:
            raise ValueError("deal time_msc must be positive")
        if type(self.magic) is not int or self.magic < 0:
            raise ValueError("deal magic must be a non-negative integer")
