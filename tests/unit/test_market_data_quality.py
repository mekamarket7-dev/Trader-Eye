from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_domain.models import QuoteSnapshot, SymbolSpec
from trader_eye_risk.market_data_quality import (
    MarketDataQualityStatus,
    evaluate_market_data_quality,
)


NOW = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)


def spec(symbol: str = "EURUSD", captured_at: datetime = NOW) -> SymbolSpec:
    return SymbolSpec(
        symbol=symbol,
        digits=5,
        point=Decimal("0.00001"),
        tick_size=Decimal("0.00001"),
        tick_value=Decimal("1"),
        contract_size=Decimal("100000"),
        volume_min=Decimal("0.01"),
        volume_max=Decimal("100"),
        volume_step=Decimal("0.01"),
        trade_mode=4,
        captured_at_utc=captured_at,
    )


def quote(
    symbol: str = "EURUSD",
    *,
    bid: str = "1.10000",
    ask: str = "1.10020",
    captured_at: datetime = NOW,
    source_at: datetime = NOW,
) -> QuoteSnapshot:
    return QuoteSnapshot(
        symbol=symbol,
        bid=Decimal(bid),
        ask=Decimal(ask),
        time_msc=int(source_at.timestamp() * 1000),
        captured_at_utc=captured_at,
    )


def evaluate(*, quotes=None, specs=None, required=("EURUSD",), **overrides):
    args = {
        "required_symbols": required,
        "quotes": quotes if quotes is not None else {"EURUSD": quote()},
        "symbol_specs": specs if specs is not None else {"EURUSD": spec()},
        "now_utc": NOW,
    }
    args.update(overrides)
    return evaluate_market_data_quality(**args)


def test_valid_quote_and_complete_symbol_spec_are_accepted():
    report = evaluate(max_spread_points=Decimal("30"))
    assert report.status is MarketDataQualityStatus.READY
    assert report.is_usable
    assert report.checked_symbols == ("EURUSD",)
    assert report.spread_points_by_symbol == (("EURUSD", Decimal("20")),)
    assert report.reason_codes == ()


def test_missing_quote_or_symbol_spec_rejects_snapshot():
    no_quote = evaluate(quotes={})
    no_spec = evaluate(specs={})
    assert "EURUSD:QUOTE_MISSING" in no_quote.reason_codes
    assert "EURUSD:SYMBOL_SPEC_MISSING" in no_spec.reason_codes


def test_recently_captured_but_stale_source_tick_is_rejected():
    stale = quote(source_at=NOW - timedelta(seconds=11))
    report = evaluate(quotes={"EURUSD": stale})
    assert report.status is MarketDataQualityStatus.REJECTED
    assert "EURUSD:QUOTE_SOURCE_STALE" in report.reason_codes


def test_future_source_tick_beyond_clock_skew_is_rejected():
    future = quote(source_at=NOW + timedelta(seconds=3))
    report = evaluate(quotes={"EURUSD": future})
    assert "EURUSD:QUOTE_SOURCE_FUTURE" in report.reason_codes


def test_stale_capture_and_stale_symbol_spec_are_rejected():
    stale_quote = quote(captured_at=NOW - timedelta(seconds=6))
    stale_spec = spec(captured_at=NOW - timedelta(seconds=301))
    report = evaluate(quotes={"EURUSD": stale_quote}, specs={"EURUSD": stale_spec})
    assert "EURUSD:QUOTE_CAPTURE_STALE_OR_FUTURE" in report.reason_codes
    assert "EURUSD:SYMBOL_SPEC_STALE_OR_FUTURE" in report.reason_codes


def test_spread_limit_uses_symbol_point_not_assumed_pip_size():
    report = evaluate(max_spread_points=Decimal("15"))
    assert "EURUSD:SPREAD_LIMIT_EXCEEDED" in report.reason_codes


def test_policy_spread_limit_is_optional_but_never_invented():
    report = evaluate()
    assert report.status is MarketDataQualityStatus.READY


def test_symbol_key_and_payload_identity_must_match():
    report = evaluate(quotes={"EURUSD": quote("GBPUSD")})
    assert "EURUSD:SYMBOL_IDENTITY_MISMATCH" in report.reason_codes


def test_duplicate_required_symbols_are_checked_once():
    report = evaluate(required=("EURUSD", "EURUSD"))
    assert report.checked_symbols == ("EURUSD",)


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("tick_value", "EURUSD:SYMBOL_TICK_VALUE_UNAVAILABLE"),
        ("contract_size", "EURUSD:SYMBOL_CONTRACT_SIZE_UNAVAILABLE"),
    ],
)
def test_missing_execution_critical_symbol_metadata_rejects(field, reason):
    incomplete = replace(spec(), **{field: Decimal("0")})
    report = evaluate(specs={"EURUSD": incomplete})
    assert report.status is MarketDataQualityStatus.REJECTED
    assert reason in report.reason_codes


def test_invalid_tick_size_is_rejected_by_canonical_symbol_spec():
    with pytest.raises(ValueError, match="tick_size must be a finite positive Decimal"):
        replace(spec(), tick_size=Decimal("0"))


def test_disabled_symbol_rejects_even_with_fresh_quote_and_spec():
    disabled = replace(spec(), trade_mode=0)
    report = evaluate(specs={"EURUSD": disabled})
    assert "EURUSD:SYMBOL_TRADING_DISABLED" in report.reason_codes


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_quote_capture_age_seconds": 0},
        {"max_quote_source_age_seconds": True},
        {"max_source_future_skew_seconds": -1},
        {"max_symbol_spec_age_seconds": 1.5},
        {"max_spread_points": Decimal("0")},
    ],
)
def test_invalid_quality_policy_inputs_are_rejected(kwargs):
    with pytest.raises(ValueError):
        evaluate(**kwargs)


def test_naive_clock_is_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate(now_utc=datetime(2026, 12, 24, 10, 0))
