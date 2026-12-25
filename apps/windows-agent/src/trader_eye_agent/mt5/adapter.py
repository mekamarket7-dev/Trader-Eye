"""MetaTrader 5 Python integration, read-only by construction."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from trader_eye_agent.broker import BrokerConnectionError
from trader_eye_domain.history import DealSnapshot, HistoricalOrderSnapshot
from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.models import (
    AccountSnapshot,
    OrderSnapshot,
    PositionSnapshot,
    QuoteSnapshot,
    SymbolSpec,
)


def _decimal(value: Any) -> Decimal:
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("MT5 returned a non-finite numeric value")
    return result


def _utc_from_epoch(value: int | float) -> datetime:
    return datetime.fromtimestamp(value, tz=timezone.utc)


def _optional_positive_id(value: Any) -> int | None:
    parsed = int(value or 0)
    return parsed if parsed > 0 else None


def _validate_history_range(start_utc: datetime, end_utc: datetime) -> None:
    for name, value in (("start_utc", start_utc), ("end_utc", end_utc)):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
        if value.utcoffset() != timezone.utc.utcoffset(value):
            raise ValueError(f"{name} must be normalized to UTC")
    if start_utc >= end_utc:
        raise ValueError("history range start must be earlier than end")


class MetaTrader5ReadOnlyAdapter:
    """Attaches to an already-running terminal; never logs in or sends trade requests."""

    def __init__(self, mt5_module: Any | None = None) -> None:
        module: Any = mt5_module
        if module is None:
            try:
                import MetaTrader5 as module  # type: ignore[import-not-found,no-redef]
            except ImportError as exc:
                raise RuntimeError(
                    "MetaTrader5 package is unavailable; install Trader Eye with [mt5] on Windows"
                ) from exc
        self._mt5: Any = module
        self._initialized = False

    def connect(self) -> None:
        if not self._mt5.initialize():
            raise BrokerConnectionError(f"MT5 initialize failed: {self._mt5.last_error()}")
        self._initialized = True
        if not self.is_connected():
            self.close()
            raise BrokerConnectionError("MT5 terminal initialized but broker connection is down")

    def is_connected(self) -> bool:
        if not self._initialized:
            return False
        terminal = self._mt5.terminal_info()
        return terminal is not None and bool(getattr(terminal, "connected", False))

    def _require_connection(self) -> None:
        if not self.is_connected():
            raise BrokerConnectionError("MT5 terminal/broker connection is not healthy")

    def account_snapshot(self) -> AccountSnapshot:
        self._require_connection()
        info = self._mt5.account_info()
        if info is None:
            raise BrokerConnectionError(f"MT5 account_info failed: {self._mt5.last_error()}")
        return AccountSnapshot(
            login=int(info.login),
            server=str(info.server),
            currency=str(info.currency),
            balance=_decimal(info.balance),
            equity=_decimal(info.equity),
            margin=_decimal(info.margin),
            margin_free=_decimal(info.margin_free),
            leverage=int(info.leverage),
            captured_at_utc=datetime.now(timezone.utc),
        )

    def discover_fx_and_metals(self) -> tuple[Any, ...]:
        """Discover the focused FX, gold, silver and crude-oil universe (read-only)."""
        self._require_connection()
        from trader_eye_agent.instrument_universe import discover_priority_universe

        rows = self._mt5.symbols_get()
        if rows is None:
            raise BrokerConnectionError(f"MT5 symbols_get failed: {self._mt5.last_error()}")
        disabled_mode = getattr(self._mt5, "SYMBOL_TRADE_MODE_DISABLED", 0)
        try:
            return discover_priority_universe(rows, disabled_trade_mode=int(disabled_mode))
        except ValueError as exc:
            raise BrokerConnectionError(f"MT5 symbol catalog is invalid: {exc}") from exc

    def symbol_spec(self, symbol: str) -> SymbolSpec:
        self._require_connection()
        info = self._mt5.symbol_info(symbol)
        if info is None:
            raise BrokerConnectionError(f"symbol_info({symbol}) failed: {self._mt5.last_error()}")
        return SymbolSpec(
            symbol=symbol,
            digits=int(info.digits),
            point=_decimal(info.point),
            tick_size=_decimal(getattr(info, "trade_tick_size", info.point)),
            # Stop-loss risk must use MT5's loss-side value in the deposit currency.
            # If the broker/terminal does not expose it, zero forces SAFE_HOLD.
            tick_value=_decimal(getattr(info, "trade_tick_value_loss", 0)),
            contract_size=_decimal(getattr(info, "trade_contract_size", 0)),
            volume_min=_decimal(info.volume_min),
            volume_max=_decimal(info.volume_max),
            volume_step=_decimal(info.volume_step),
            trade_mode=int(info.trade_mode),
            captured_at_utc=datetime.now(timezone.utc),
        )

    def quote(self, symbol: str) -> QuoteSnapshot:
        self._require_connection()
        tick = self._mt5.symbol_info_tick(symbol)
        if tick is None:
            raise BrokerConnectionError(f"symbol_info_tick({symbol}) failed: {self._mt5.last_error()}")
        return QuoteSnapshot(
            symbol=symbol,
            bid=_decimal(tick.bid),
            ask=_decimal(tick.ask),
            time_msc=int(tick.time_msc),
            captured_at_utc=datetime.now(timezone.utc),
        )

    def positions(self) -> tuple[PositionSnapshot, ...]:
        self._require_connection()
        rows = self._mt5.positions_get()
        if rows is None:
            raise BrokerConnectionError(f"positions_get failed: {self._mt5.last_error()}")
        result = []
        for row in rows:
            if row.type not in {self._mt5.POSITION_TYPE_BUY, self._mt5.POSITION_TYPE_SELL}:
                raise ValueError(f"Unsupported MT5 position type: {row.type}")
            side = "BUY" if row.type == self._mt5.POSITION_TYPE_BUY else "SELL"
            result.append(
                PositionSnapshot(
                    ticket=int(row.ticket),
                    symbol=str(row.symbol),
                    position_identifier=(
                        int(row.identifier) if getattr(row, "identifier", None) is not None else None
                    ),
                    side=side,
                    volume=_decimal(row.volume),
                    price_open=_decimal(row.price_open),
                    stop_loss=_decimal(row.sl),
                    take_profit=_decimal(row.tp),
                    profit=_decimal(row.profit),
                    time_utc=_utc_from_epoch(row.time),
                )
            )
        return tuple(result)

    def orders(self) -> tuple[OrderSnapshot, ...]:
        self._require_connection()
        rows = self._mt5.orders_get()
        if rows is None:
            raise BrokerConnectionError(f"orders_get failed: {self._mt5.last_error()}")
        result = []
        for row in rows:
            result.append(
                OrderSnapshot(
                    ticket=int(row.ticket),
                    symbol=str(row.symbol),
                    order_type=str(row.type),
                    volume_initial=_decimal(row.volume_initial),
                    volume_current=_decimal(row.volume_current),
                    price_open=_decimal(row.price_open),
                    stop_loss=_decimal(row.sl),
                    take_profit=_decimal(row.tp),
                    time_setup_utc=_utc_from_epoch(row.time_setup),
                    magic=int(getattr(row, "magic", 0) or 0),
                    comment=str(getattr(row, "comment", "") or ""),
                )
            )
        return tuple(result)

    def history_orders(
        self, start_utc: datetime, end_utc: datetime
    ) -> tuple[HistoricalOrderSnapshot, ...]:
        """Read historical orders; None means broker API failure, empty means no matches."""
        _validate_history_range(start_utc, end_utc)
        self._require_connection()
        rows = self._mt5.history_orders_get(start_utc, end_utc)
        if rows is None:
            raise BrokerConnectionError(
                f"history_orders_get failed: {self._mt5.last_error()}"
            )
        result = []
        for row in rows:
            setup_msc = int(getattr(row, "time_setup_msc", 0) or 0)
            done_msc = int(getattr(row, "time_done_msc", 0) or 0)
            setup_epoch = float(row.time_setup)
            done_epoch = float(getattr(row, "time_done", 0) or 0)
            result.append(
                HistoricalOrderSnapshot(
                    ticket=int(row.ticket),
                    position_id=_optional_positive_id(getattr(row, "position_id", 0)),
                    symbol=str(row.symbol),
                    order_type=str(row.type),
                    state=str(row.state),
                    volume_initial=_decimal(row.volume_initial),
                    volume_current=_decimal(row.volume_current),
                    price_open=_decimal(row.price_open),
                    price_current=_decimal(getattr(row, "price_current", row.price_open)),
                    stop_loss=_decimal(getattr(row, "sl", 0)),
                    take_profit=_decimal(getattr(row, "tp", 0)),
                    setup_at_utc=_utc_from_epoch(setup_epoch),
                    done_at_utc=None if done_epoch <= 0 else _utc_from_epoch(done_epoch),
                    setup_time_msc=setup_msc if setup_msc > 0 else int(setup_epoch * 1000),
                    done_time_msc=done_msc,
                    magic=int(getattr(row, "magic", 0) or 0),
                    comment=str(getattr(row, "comment", "") or ""),
                )
            )
        return tuple(sorted(result, key=lambda item: (item.setup_time_msc, item.ticket)))

    def history_deals(
        self, start_utc: datetime, end_utc: datetime
    ) -> tuple[DealSnapshot, ...]:
        """Read historical deals; never treats an API error as an empty history."""
        _validate_history_range(start_utc, end_utc)
        self._require_connection()
        rows = self._mt5.history_deals_get(start_utc, end_utc)
        if rows is None:
            raise BrokerConnectionError(
                f"history_deals_get failed: {self._mt5.last_error()}"
            )
        result = []
        for row in rows:
            result.append(
                DealSnapshot(
                    ticket=int(row.ticket),
                    order_ticket=_optional_positive_id(getattr(row, "order", 0)),
                    position_id=_optional_positive_id(getattr(row, "position_id", 0)),
                    symbol=str(row.symbol),
                    deal_type=str(row.type),
                    entry_type=str(row.entry),
                    volume=_decimal(row.volume),
                    price=_decimal(row.price),
                    commission=_decimal(getattr(row, "commission", 0)),
                    swap=_decimal(getattr(row, "swap", 0)),
                    profit=_decimal(getattr(row, "profit", 0)),
                    fee=_decimal(getattr(row, "fee", 0)),
                    time_utc=_utc_from_epoch(float(row.time)),
                    time_msc=int(row.time_msc),
                    magic=int(getattr(row, "magic", 0)),
                    reason=int(getattr(row, "reason", 0)),
                )
            )
        return tuple(sorted(result, key=lambda item: (item.time_msc, item.ticket)))


    def history_bars(
        self, symbol: str, timeframe: BarTimeframe,
        start_utc: datetime, end_utc: datetime,
    ) -> tuple[OHLCBar, ...]:
        """Read only fully closed OHLC bars from MT5; no forming candle is persisted."""
        _validate_history_range(start_utc, end_utc)
        self._require_connection()
        if not symbol.strip() or symbol != symbol.upper():
            raise ValueError("symbol must be a non-empty uppercase broker symbol")
        mt5_timeframe = getattr(self._mt5, f"TIMEFRAME_{timeframe.value}", None)
        if mt5_timeframe is None:
            raise BrokerConnectionError(
                f"MT5 timeframe constant TIMEFRAME_{timeframe.value} is unavailable"
            )
        rows = self._mt5.copy_rates_range(symbol, mt5_timeframe, start_utc, end_utc)
        if rows is None:
            raise BrokerConnectionError(
                f"MT5 copy_rates_range({symbol},{timeframe.value}) failed: {self._mt5.last_error()}"
            )
        captured_at = datetime.now(timezone.utc)
        result: list[OHLCBar] = []
        for row in rows:
            opened = _utc_from_epoch(int(row["time"]))
            if opened + timeframe.duration > end_utc:
                continue
            result.append(
                OHLCBar(
                    symbol=symbol, timeframe=timeframe, open_time_utc=opened,
                    open=_decimal(row["open"]), high=_decimal(row["high"]),
                    low=_decimal(row["low"]), close=_decimal(row["close"]),
                    tick_volume=int(row["tick_volume"]),
                    spread_points=int(row["spread"]),
                    real_volume=int(row["real_volume"]),
                    captured_at_utc=captured_at, source="MT5",
                )
            )
        ordered = tuple(sorted(result, key=lambda bar: bar.open_time_utc))
        if any(left.open_time_utc == right.open_time_utc
               for left, right in zip(ordered, ordered[1:], strict=False)):
            raise BrokerConnectionError("MT5 returned duplicate OHLC bar timestamps")
        return ordered

    def calculate_margin(
        self, symbol: str, side: str, volume: Decimal, price: Decimal
    ) -> Decimal:
        """Ask MT5 to calculate margin for an exact hypothetical order; never submits it."""
        self._require_connection()
        if side not in {"BUY", "SELL"} or not symbol.strip():
            raise ValueError("symbol and BUY/SELL side are required")
        if not volume.is_finite() or volume <= 0 or not price.is_finite() or price <= 0:
            raise ValueError("margin calculation volume and price must be finite and positive")
        order_type = (
            self._mt5.ORDER_TYPE_BUY if side == "BUY" else self._mt5.ORDER_TYPE_SELL
        )
        result = self._mt5.order_calc_margin(order_type, symbol, float(volume), float(price))
        if result is None:
            raise BrokerConnectionError(
                f"MT5 order_calc_margin failed: {self._mt5.last_error()}"
            )
        margin = _decimal(result)
        if margin <= 0:
            raise BrokerConnectionError("MT5 returned a non-positive hypothetical margin")
        return margin

    def close(self) -> None:
        if self._initialized:
            self._mt5.shutdown()
            self._initialized = False
