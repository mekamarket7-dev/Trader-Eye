from types import SimpleNamespace
import pytest
from trader_eye_agent.instrument_universe import classify_instrument, discover_fx_and_metals


def row(name, base, quote, *, path="", description="", trade_mode=4):
    return SimpleNamespace(name=name, currency_base=base, currency_profit=quote,
                           path=path, description=description, trade_mode=trade_mode)


def test_classifies_fx_and_preserves_broker_symbol_suffixes():
    found = discover_fx_and_metals([
        row("EURUSD.a", "EUR", "USD"), row("USDJPY-pro", "USD", "JPY"),
        row("EURGBP", "EUR", "GBP"),
    ])
    assert [(x.symbol, x.asset_class) for x in found] == [
        ("EURGBP", "FX"), ("EURUSD.a", "FX"), ("USDJPY-pro", "FX")
    ]


def test_classifies_gold_and_silver_from_broker_metadata():
    found = discover_fx_and_metals([
        row("XAUUSD", "XAU", "USD"), row("XAGUSD.raw", "XAG", "USD"),
        row("GOLDmicro", "", "", path="Metals\\Gold"),
        row("SILVER", "", "", description="Silver spot"),
    ])
    assert [(x.symbol, x.asset_class) for x in found] == [
        ("GOLDmicro", "METAL"), ("SILVER", "METAL"),
        ("XAGUSD.raw", "METAL"), ("XAUUSD", "METAL"),
    ]


def test_excludes_disabled_symbols_and_non_fx_cfds():
    assert discover_fx_and_metals([
        row("EURUSD", "EUR", "USD", trade_mode=0),
        row("US500", "", "USD", path="Indices\\US"),
        row("BTCUSD", "BTC", "USD"),
    ]) == ()


def test_missing_catalog_is_not_treated_as_empty():
    with pytest.raises(ValueError, match="catalog is unavailable"):
        discover_fx_and_metals(None)


def test_conflicting_duplicate_metadata_is_rejected():
    with pytest.raises(ValueError, match="conflicting MT5 metadata"):
        discover_fx_and_metals([row("EURUSD", "EUR", "USD"), row("EURUSD", "EUR", "GBP")])
