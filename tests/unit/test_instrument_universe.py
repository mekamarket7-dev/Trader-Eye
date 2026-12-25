from types import SimpleNamespace

import pytest

from trader_eye_agent.instrument_universe import discover_priority_universe


def row(name, base="", quote="", *, path="", description="", trade_mode=4):
    return SimpleNamespace(
        name=name,
        currency_base=base,
        currency_profit=quote,
        path=path,
        description=description,
        trade_mode=trade_mode,
    )


def test_selects_priority_fx_pairs_and_preserves_broker_suffixes():
    rows = [
        row("EURUSD.a", "EUR", "USD"),
        row("GBPUSD", "GBP", "USD"),
        row("USDJPY.pro", "USD", "JPY"),
        row("EURGBP", "EUR", "GBP"),
        row("GBPJPY", "GBP", "JPY"),
        row("EURJPY", "EUR", "JPY"),
        row("AUDJPY", "AUD", "JPY"),
        row("USDMXN", "USD", "MXN"),
    ]
    found = discover_priority_universe(rows)
    assert {item.canonical for item in found} == {
        "EURUSD",
        "GBPUSD",
        "USDJPY",
        "EURGBP",
        "GBPJPY",
        "EURJPY",
        "AUDJPY",
    }
    assert next(item for item in found if item.canonical == "EURUSD").symbol == "EURUSD.a"


def test_selects_only_gold_silver_and_crude_oil():
    found = discover_priority_universe(
        [
            row("XAUUSD", "XAU", "USD"),
            row("XAGUSD.raw", "XAG", "USD"),
            row(
                "WTI.cash",
                path="Commodities\\Energy",
                description="West Texas Intermediate Crude Oil",
            ),
            row(
                "BRENT",
                path="Commodities\\Energy",
                description="Brent Crude Oil",
            ),
            row("XPTUSD", "XPT", "USD"),
            row("NATGAS", path="Energy", description="Natural Gas"),
            row("HEATINGOIL", path="Energy", description="Heating Oil"),
            row("FUELOIL", path="Energy", description="Fuel Oil"),
            row("OILINDEX", path="Energy", description="Energy sector index"),
        ]
    )
    assert {(item.asset_class, item.canonical) for item in found} == {
        ("METAL", "XAUUSD"),
        ("METAL", "XAGUSD"),
        ("ENERGY", "CRUDE_OIL"),
    }
    assert len([item for item in found if item.asset_class == "ENERGY"]) == 2


def test_excludes_disabled_symbols_and_unrequested_pairs():
    assert discover_priority_universe(
        [
            row("EURUSD", "EUR", "USD", trade_mode=0),
            row("USDMXN", "USD", "MXN"),
            row("BTCUSD", "BTC", "USD"),
        ]
    ) == ()


def test_missing_catalog_fails_closed():
    with pytest.raises(ValueError, match="catalog is unavailable"):
        discover_priority_universe(None)
