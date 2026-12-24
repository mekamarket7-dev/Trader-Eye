"""Read-only broker port; deliberately exposes no trading methods."""

from datetime import datetime
from decimal import Decimal
from typing import Protocol

from trader_eye_domain.history import DealSnapshot, HistoricalOrderSnapshot
from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.models import (
    AccountSnapshot,
    OrderSnapshot,
    PositionSnapshot,
    QuoteSnapshot,
    SymbolSpec,
)


class BrokerConnectionError(RuntimeError):
    """Broker terminal is unavailable or disconnected."""


class ReadOnlyBroker(Protocol):
    def connect(self) -> None: ...
    def is_connected(self) -> bool: ...
    def account_snapshot(self) -> AccountSnapshot: ...
    def symbol_spec(self, symbol: str) -> SymbolSpec: ...
    def quote(self, symbol: str) -> QuoteSnapshot: ...
    def positions(self) -> tuple[PositionSnapshot, ...]: ...
    def orders(self) -> tuple[OrderSnapshot, ...]: ...
    def history_orders(
        self, start_utc: datetime, end_utc: datetime
    ) -> tuple[HistoricalOrderSnapshot, ...]: ...
    def history_deals(
        self, start_utc: datetime, end_utc: datetime
    ) -> tuple[DealSnapshot, ...]: ...
    def history_bars(
        self, symbol: str, timeframe: BarTimeframe,
        start_utc: datetime, end_utc: datetime,
    ) -> tuple[OHLCBar, ...]: ...
    def calculate_margin(
        self, symbol: str, side: str, volume: Decimal, price: Decimal
    ) -> Decimal: ...
    def close(self) -> None: ...
