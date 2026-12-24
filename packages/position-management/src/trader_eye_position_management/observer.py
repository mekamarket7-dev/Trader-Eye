"""Read-only inspection of protective levels and position consistency."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Iterable

from trader_eye_domain.models import PositionSnapshot, QuoteSnapshot


class PositionAlertCode(StrEnum):
    MISSING_STOP_LOSS = "MISSING_STOP_LOSS"
    MISSING_TAKE_PROFIT = "MISSING_TAKE_PROFIT"
    INVALID_PROTECTIVE_LEVELS = "INVALID_PROTECTIVE_LEVELS"
    QUOTE_UNAVAILABLE = "QUOTE_UNAVAILABLE"
    POSITION_SYMBOL_MISMATCH = "POSITION_SYMBOL_MISMATCH"


@dataclass(frozen=True, slots=True)
class PositionAlert:
    ticket: int
    symbol: str
    code: PositionAlertCode
    detail: str


@dataclass(frozen=True, slots=True)
class PositionObservation:
    ticket: int
    symbol: str
    side: str
    stop_loss_present: bool
    take_profit_present: bool
    mark_price: Decimal | None
    unrealized_profit: Decimal
    alerts: tuple[PositionAlert, ...]


def observe_positions(
    positions: Iterable[PositionSnapshot],
    quotes: dict[str, QuoteSnapshot],
) -> tuple[PositionObservation, ...]:
    """Inspect broker snapshots without mutating positions or issuing trade actions."""
    observations: list[PositionObservation] = []
    for position in positions:
        alerts: list[PositionAlert] = []
        stop_present = position.stop_loss > 0
        target_present = position.take_profit > 0
        if not stop_present:
            alerts.append(
                PositionAlert(
                    position.ticket, position.symbol, PositionAlertCode.MISSING_STOP_LOSS,
                    "Broker snapshot reports no stop-loss protection.",
                )
            )
        if not target_present:
            alerts.append(
                PositionAlert(
                    position.ticket, position.symbol, PositionAlertCode.MISSING_TAKE_PROFIT,
                    "Broker snapshot reports no take-profit level.",
                )
            )

        quote = quotes.get(position.symbol)
        mark_price: Decimal | None = None
        if quote is None:
            alerts.append(
                PositionAlert(
                    position.ticket, position.symbol, PositionAlertCode.QUOTE_UNAVAILABLE,
                    "No quote snapshot is available for this position symbol.",
                )
            )
        else:
            if quote.symbol != position.symbol:
                alerts.append(
                    PositionAlert(
                        position.ticket, position.symbol,
                        PositionAlertCode.POSITION_SYMBOL_MISMATCH,
                        "Quote symbol does not match the position symbol.",
                    )
                )
            else:
                mark_price = quote.bid if position.side == "BUY" else quote.ask

        if stop_present and target_present:
            if position.side == "BUY" and (
                position.stop_loss >= position.price_open
                or position.take_profit <= position.price_open
            ):
                alerts.append(
                    PositionAlert(
                        position.ticket, position.symbol,
                        PositionAlertCode.INVALID_PROTECTIVE_LEVELS,
                        "BUY protective levels are not on their expected sides of entry.",
                    )
                )
            if position.side == "SELL" and (
                position.stop_loss <= position.price_open
                or position.take_profit >= position.price_open
            ):
                alerts.append(
                    PositionAlert(
                        position.ticket, position.symbol,
                        PositionAlertCode.INVALID_PROTECTIVE_LEVELS,
                        "SELL protective levels are not on their expected sides of entry.",
                    )
                )

        observations.append(
            PositionObservation(
                ticket=position.ticket,
                symbol=position.symbol,
                side=position.side,
                stop_loss_present=stop_present,
                take_profit_present=target_present,
                mark_price=mark_price,
                unrealized_profit=position.profit,
                alerts=tuple(alerts),
            )
        )
    return tuple(observations)
