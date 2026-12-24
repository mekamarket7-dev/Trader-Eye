from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.market_data import BarTimeframe, OHLCBar
from trader_eye_domain.regime import (
    MarketRegime, RegimeThresholds, classify_market_regime,
)


def make_bars(count: int = 60, *, step: str = "0.0010") -> tuple[OHLCBar, ...]:
    start = datetime(2026, 12, 24, tzinfo=timezone.utc)
    result = []
    price = Decimal("1.1000")
    for index in range(count):
        opened = start + timedelta(minutes=5 * index)
        move = Decimal(step)
        current = price + move
        result.append(OHLCBar(
            "EURUSD", BarTimeframe.M5, opened,
            price, max(price, current) + Decimal("0.0002"),
            min(price, current) - Decimal("0.0002"), current,
            100, 10, 0, opened + timedelta(minutes=5),
        ))
        price = current
    return tuple(result)


def thresholds() -> RegimeThresholds:
    return RegimeThresholds(
        lookback=14, minimum_bars=30, trending_adx=Decimal("25"),
        ranging_adx=Decimal("18"), trending_efficiency=Decimal("0.35"),
        high_volatility_atr_fraction=Decimal("0.02"),
        breakout_atr_expansion_ratio=Decimal("1.5"),
    )


def test_regime_classifier_is_deterministic_and_reports_evidence():
    report = classify_market_regime(make_bars(), thresholds())
    assert report.symbol == "EURUSD"
    assert report.bars_used == 60
    assert report.adx is not None
    assert report.efficiency_ratio is not None
    assert report.evidence
    assert report.regime in set(MarketRegime)


def test_regime_classifier_rejects_insufficient_or_mixed_time_series():
    with pytest.raises(ValueError, match="insufficient bars"):
        classify_market_regime(make_bars(10), thresholds())
    mixed = list(make_bars())
    mixed[-1] = OHLCBar(
        "GBPUSD", BarTimeframe.M5, mixed[-1].open_time_utc,
        mixed[-1].open, mixed[-1].high, mixed[-1].low, mixed[-1].close,
        100, 10, 0, mixed[-1].captured_at_utc,
    )
    with pytest.raises(ValueError, match="one symbol"):
        classify_market_regime(mixed, thresholds())


def test_regime_thresholds_require_explicit_valid_calibration():
    with pytest.raises(ValueError, match="below"):
        RegimeThresholds(
            14, 30, Decimal("18"), Decimal("18"), Decimal("0.35"),
            Decimal("0.02"), Decimal("1.5"),
        )
