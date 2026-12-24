"""OHLC-derived TPO estimate; explicitly not a traded-volume profile."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from typing import Sequence

from trader_eye_domain.market_data import OHLCBar


@dataclass(frozen=True, slots=True)
class TPOProfileReport:
    symbol: str
    timeframe: str
    price_step: Decimal
    point_of_control: Decimal
    value_area_high: Decimal
    value_area_low: Decimal
    value_area_fraction: Decimal
    total_tpo: int
    price_bin_counts: tuple[tuple[Decimal, int], ...]
    data_quality: str
    limitations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DataAvailabilityReport:
    status: str
    reason_code: str
    explanation: str


def calculate_tpo_profile(
    bars: Sequence[OHLCBar],
    *,
    price_step: Decimal,
    value_area_fraction: Decimal = Decimal("0.70"),
) -> TPOProfileReport:
    if not bars:
        raise ValueError("TPO profile requires bars from one explicit session window")
    if not price_step.is_finite() or price_step <= 0:
        raise ValueError("price_step must be finite and positive")
    if not value_area_fraction.is_finite() or not (
        Decimal("0.50") <= value_area_fraction <= Decimal("1")
    ):
        raise ValueError("value_area_fraction must be between 0.50 and 1")
    first = bars[0]
    previous = None
    counts: dict[int, int] = {}
    for bar in bars:
        if (bar.symbol, bar.timeframe) != (first.symbol, first.timeframe):
            raise ValueError("TPO input must contain one symbol and timeframe")
        if previous is not None and bar.open_time_utc <= previous:
            raise ValueError("TPO bars must be strictly chronological")
        if not bar.is_closed_at_capture:
            raise ValueError("TPO profile requires closed bars")
        previous = bar.open_time_utc
        low_bin = int((bar.low / price_step).to_integral_value(rounding=ROUND_FLOOR))
        high_bin = int((bar.high / price_step).to_integral_value(rounding=ROUND_FLOOR))
        if high_bin - low_bin > 10000:
            raise ValueError("price_step creates an excessive number of bins for one bar")
        for index in range(low_bin, high_bin + 1):
            counts[index] = counts.get(index, 0) + 1
    if not counts:
        raise ValueError("TPO profile contains no price bins")
    last_close = bars[-1].close
    poc_bin = max(
        counts,
        key=lambda index: (
            counts[index],
            -abs((Decimal(index) + Decimal("0.5")) * price_step - last_close),
            -index,
        ),
    )
    total_tpo = sum(counts.values())
    target = int(
        (Decimal(total_tpo) * value_area_fraction).to_integral_value(rounding=ROUND_CEILING)
    )
    included = {poc_bin}
    included_count = counts[poc_bin]
    while included_count < target:
        lower_candidates = [index for index in counts if index < min(included)]
        upper_candidates = [index for index in counts if index > max(included)]
        lower = max(lower_candidates) if lower_candidates else None
        upper = min(upper_candidates) if upper_candidates else None
        lower_count = counts.get(lower, 0) if lower is not None else 0
        upper_count = counts.get(upper, 0) if upper is not None else 0
        if lower is None and upper is None:
            break
        chosen = lower if lower_count >= upper_count and lower is not None else upper
        if chosen is None:
            break
        included.add(chosen)
        included_count += counts[chosen]
    def center(index: int) -> Decimal:
        return (Decimal(index) + Decimal("0.5")) * price_step
    ordered_counts = tuple(
        (center(index), counts[index]) for index in sorted(counts)
    )
    return TPOProfileReport(
        first.symbol, first.timeframe.value, price_step, center(poc_bin),
        center(max(included)), center(min(included)), value_area_fraction,
        total_tpo, ordered_counts, "OHLC_RANGE_ESTIMATE",
        ("EACH_BAR_COUNTS_ON_EVERY_PRICE_BIN_BETWEEN_ITS_LOW_AND_HIGH",
         "THIS_IS_NOT_TRUE_TRADE_BY_TRADE_TPO_OR_VOLUME_PROFILE",
         "SESSION_BOUNDARIES_AND_TIMEZONE_MUST_BE_SUPPLIED_BY_THE_CALLER"),
    )


def assess_volume_profile_availability(
    bars: Sequence[OHLCBar],
) -> DataAvailabilityReport:
    if not bars:
        return DataAvailabilityReport(
            "UNAVAILABLE", "NO_MARKET_BARS", "No broker OHLC bars were supplied."
        )
    return DataAvailabilityReport(
        "UNAVAILABLE",
        "PER_PRICE_VOLUME_NOT_SUPPLIED",
        "MT5 tick_volume and real_volume are bar aggregates; they do not identify "
        "volume traded at each price. A volume profile cannot be reconstructed "
        "without a qualified per-price volume feed.",
    )


def assess_order_flow_availability(
    *, bid_ask_volume_by_price_available: bool,
) -> DataAvailabilityReport:
    if bid_ask_volume_by_price_available:
        return DataAvailabilityReport(
            "INPUT_PRESENT_UNQUALIFIED",
            "SOURCE_QUALIFICATION_REQUIRED",
            "Bid/ask volume availability was asserted, but source semantics, coverage, "
            "timestamp integrity and broker qualification are not yet verified.",
        )
    return DataAvailabilityReport(
        "UNAVAILABLE",
        "BID_ASK_VOLUME_NOT_SUPPLIED",
        "Spot FX OHLC and tick volume do not provide centralized bid/ask traded volume, "
        "footprint or delta.",
    )
