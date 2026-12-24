"""Conservative Elliott impulse candidates from confirmed alternating swings."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Sequence

from trader_eye_domain.market_data import OHLCBar
from trader_eye_domain.price_action import ConfirmedSwing, detect_confirmed_swings


class ElliottCountStatus(StrEnum):
    PROVISIONAL = "PROVISIONAL"
    AMBIGUOUS = "AMBIGUOUS"
    NO_VALID_COUNT = "NO_VALID_COUNT"


@dataclass(frozen=True, slots=True)
class ElliottImpulseCandidate:
    direction: str
    pivots: tuple[ConfirmedSwing, ...]
    wave_lengths: tuple[Decimal, Decimal, Decimal, Decimal, Decimal]
    wave_three_is_not_shortest: bool
    wave_four_non_overlap: bool
    wave_two_within_origin: bool
    truncated_wave_five: bool
    invalidation_price: Decimal


@dataclass(frozen=True, slots=True)
class ElliottWaveReport:
    symbol: str
    timeframe: str
    status: ElliottCountStatus
    direction: str | None
    candidates: tuple[ElliottImpulseCandidate, ...]
    evidence: tuple[str, ...]
    confidence_status: str
    decision_role: str
    as_of_utc: datetime


def _alternating_swings(swings: tuple[ConfirmedSwing, ...]) -> tuple[ConfirmedSwing, ...]:
    result: list[ConfirmedSwing] = []
    for swing in swings:
        if result and result[-1].kind == swing.kind:
            previous = result[-1]
            more_extreme = (
                swing.price > previous.price if swing.kind == "HIGH"
                else swing.price < previous.price
            )
            if more_extreme:
                result[-1] = swing
        else:
            result.append(swing)
    return tuple(result)


def _candidate(pivots: tuple[ConfirmedSwing, ...]) -> ElliottImpulseCandidate | None:
    kinds = tuple(item.kind for item in pivots)
    if kinds == ("LOW", "HIGH", "LOW", "HIGH", "LOW", "HIGH"):
        direction = "BULLISH"
        p = tuple(item.price for item in pivots)
        lengths = (p[1] - p[0], p[1] - p[2], p[3] - p[2],
                   p[3] - p[4], p[5] - p[4])
        wave_two_within_origin = p[2] > p[0]
        wave_four_non_overlap = p[4] > p[1]
        invalidation = p[0]
        truncated = p[5] <= p[3]
    elif kinds == ("HIGH", "LOW", "HIGH", "LOW", "HIGH", "LOW"):
        direction = "BEARISH"
        p = tuple(item.price for item in pivots)
        lengths = (p[0] - p[1], p[2] - p[1], p[2] - p[3],
                   p[4] - p[3], p[4] - p[5])
        wave_two_within_origin = p[2] < p[0]
        wave_four_non_overlap = p[4] < p[1]
        invalidation = p[0]
        truncated = p[5] >= p[3]
    else:
        return None
    if any(length <= 0 for length in lengths):
        return None
    wave_three_not_shortest = lengths[2] > min(lengths[0], lengths[4])
    if not wave_two_within_origin or not wave_four_non_overlap or not wave_three_not_shortest:
        return None
    return ElliottImpulseCandidate(
        direction, pivots, lengths, wave_three_not_shortest,
        wave_four_non_overlap, wave_two_within_origin, truncated, invalidation,
    )


def analyze_elliott_impulse(
    bars: Sequence[OHLCBar],
    *,
    left_bars: int = 2,
    right_bars: int = 2,
) -> ElliottWaveReport:
    if len(bars) < left_bars + right_bars + 7:
        raise ValueError("insufficient bars for a provisional Elliott impulse count")
    first = bars[0]
    for bar in bars:
        if (bar.symbol, bar.timeframe) != (first.symbol, first.timeframe):
            raise ValueError("Elliott input must contain one symbol and timeframe")
        if not bar.is_closed_at_capture:
            raise ValueError("Elliott input must contain closed bars")
    swings = _alternating_swings(detect_confirmed_swings(
        bars, left_bars=left_bars, right_bars=right_bars,
    ))
    candidates = tuple(
        candidate
        for index in range(len(swings) - 5)
        if (candidate := _candidate(tuple(swings[index:index + 6]))) is not None
    )
    evidence: tuple[str, ...]
    if len(candidates) == 1:
        status = ElliottCountStatus.PROVISIONAL
        direction = candidates[0].direction
        evidence = (
            "SIX_CONFIRMED_ALTERNATING_PIVOTS",
            "WAVE_2_DID_NOT_EXCEED_WAVE_1_ORIGIN",
            "WAVE_3_WAS_NOT_THE_SHORTEST_IMPULSE_WAVE",
            "WAVE_4_DID_NOT_OVERLAP_WAVE_1_PRICE_TERRITORY",
            "COUNT_REMAINS_PROVISIONAL_AND_REQUIRES_ALTERNATIVE_COUNTS",
        )
        role = "CONTEXT_ONLY"
    elif len(candidates) > 1:
        status = ElliottCountStatus.AMBIGUOUS
        direction = None
        evidence = (
            f"VALID_IMPULSE_COUNTS={len(candidates)}",
            "MULTIPLE_RULE_COMPLIANT_COUNTS_REMAIN",
            "NO_DIRECTIONAL_PREFERENCE_IS_ASSIGNED",
        )
        role = "WAIT_AMBIGUOUS"
    else:
        status = ElliottCountStatus.NO_VALID_COUNT
        direction = None
        evidence = (
            "NO_RULE_COMPLIANT_SIX_PIVOT_IMPULSE_FOUND",
            "ALTERNATIVE_OR_CORRECTIVE_COUNTS_NOT_INFERRED",
        )
        role = "WAIT_NO_VALID_COUNT"
    return ElliottWaveReport(
        first.symbol, first.timeframe.value, status, direction, candidates,
        evidence, "NOT_CALIBRATED", role, bars[-1].close_time_utc,
    )
