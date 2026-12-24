"""Deterministic comparison of successive broker position snapshots."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Iterable

from trader_eye_domain.models import PositionSnapshot


class PositionChangeCode(StrEnum):
    OPENED_OR_NEWLY_OBSERVED = "OPENED_OR_NEWLY_OBSERVED"
    CLOSED_OR_NO_LONGER_OBSERVED = "CLOSED_OR_NO_LONGER_OBSERVED"
    VOLUME_CHANGED = "VOLUME_CHANGED"
    PROTECTION_CHANGED = "PROTECTION_CHANGED"
    ENTRY_CHANGED = "ENTRY_CHANGED"


@dataclass(frozen=True, slots=True)
class PositionChange:
    ticket: int
    symbol: str
    code: PositionChangeCode
    previous_value: str | None
    current_value: str | None


@dataclass(frozen=True, slots=True)
class ReconciliationReport:
    baseline_available: bool
    previous_count: int
    current_count: int
    changes: tuple[PositionChange, ...]

    @property
    def is_consistent(self) -> bool:
        return self.baseline_available and not self.changes


def _index(items: Iterable[PositionSnapshot]) -> dict[int, PositionSnapshot]:
    indexed: dict[int, PositionSnapshot] = {}
    for item in items:
        if item.ticket in indexed:
            raise ValueError(f"duplicate broker position ticket: {item.ticket}")
        indexed[item.ticket] = item
    return indexed


def reconcile_positions(
    previous: Iterable[PositionSnapshot] | None,
    current: Iterable[PositionSnapshot],
) -> ReconciliationReport:
    """Compare snapshots; does not infer why a broker-side change occurred."""
    current_index = _index(current)
    if previous is None:
        return ReconciliationReport(False, 0, len(current_index), ())

    previous_index = _index(previous)
    changes: list[PositionChange] = []
    for ticket in sorted(previous_index.keys() - current_index.keys()):
        old = previous_index[ticket]
        changes.append(
            PositionChange(
                ticket, old.symbol, PositionChangeCode.CLOSED_OR_NO_LONGER_OBSERVED,
                str(old.volume), None,
            )
        )
    for ticket in sorted(current_index.keys() - previous_index.keys()):
        new = current_index[ticket]
        changes.append(
            PositionChange(
                ticket, new.symbol, PositionChangeCode.OPENED_OR_NEWLY_OBSERVED,
                None, str(new.volume),
            )
        )
    for ticket in sorted(previous_index.keys() & current_index.keys()):
        old, new = previous_index[ticket], current_index[ticket]
        if old.symbol != new.symbol or old.side != new.side:
            changes.append(
                PositionChange(
                    ticket, new.symbol, PositionChangeCode.ENTRY_CHANGED,
                    f"{old.symbol}:{old.side}", f"{new.symbol}:{new.side}",
                )
            )
        if old.volume != new.volume:
            changes.append(
                PositionChange(
                    ticket, new.symbol, PositionChangeCode.VOLUME_CHANGED,
                    str(old.volume), str(new.volume),
                )
            )
        if (old.stop_loss, old.take_profit) != (new.stop_loss, new.take_profit):
            changes.append(
                PositionChange(
                    ticket, new.symbol, PositionChangeCode.PROTECTION_CHANGED,
                    f"{old.stop_loss}:{old.take_profit}",
                    f"{new.stop_loss}:{new.take_profit}",
                )
            )
        if old.price_open != new.price_open:
            changes.append(
                PositionChange(
                    ticket, new.symbol, PositionChangeCode.ENTRY_CHANGED,
                    str(old.price_open), str(new.price_open),
                )
            )

    return ReconciliationReport(
        True, len(previous_index), len(current_index), tuple(changes)
    )
