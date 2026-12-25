"""Focused, broker-native trading universe for liquid FX, gold, silver and crude oil."""
from dataclasses import dataclass
from typing import Any

# Deliberately small first-stage universe. This is a research/watchlist scope,
# not a claim that these instruments are always liquid or profitable.
PRIORITY_FX_PAIRS = (
    ("EUR", "USD"),
    ("GBP", "USD"),
    ("USD", "JPY"),
    ("USD", "CHF"),
    ("USD", "CAD"),
    ("AUD", "USD"),
    ("NZD", "USD"),
    ("EUR", "GBP"),
    ("GBP", "JPY"),
    ("EUR", "JPY"),
    ("AUD", "JPY"),
)
METAL_BASES = frozenset({"XAU", "XAG"})
# Deliberately avoid a generic "oil" token: heating/fuel oils and unrelated
# instruments must not enter a crude-oil-only universe.
CRUDE_OIL_TERMS = (
    "crude",
    "wti",
    "brent",
    "west texas",
    "uk oil",
    "us oil",
)
FIAT_CODES = frozenset(
    {
        "AED", "ARS", "AUD", "BDT", "BGN", "BHD", "BRL", "CAD", "CHF", "CLP",
        "CNY", "CNH", "COP", "CZK", "DKK", "DZD", "EGP", "EUR", "GBP", "GEL",
        "HKD", "HUF", "IDR", "ILS", "INR", "ISK", "JOD", "JPY", "KES", "KRW",
        "KWD", "KZT", "MAD", "MXN", "MYR", "NGN", "NOK", "NZD", "OMR", "PEN",
        "PHP", "PKR", "PLN", "QAR", "RON", "RSD", "RUB", "SAR", "SEK", "SGD",
        "THB", "TND", "TRY", "TWD", "UAH", "UGX", "USD", "VND", "ZAR",
    }
)


@dataclass(frozen=True, slots=True)
class InstrumentDescriptor:
    symbol: str
    asset_class: str
    currency_base: str
    currency_profit: str
    path: str
    trade_mode: int
    canonical: str


def _text(row: Any, field: str) -> str:
    return str(getattr(row, field, "") or "").strip()


def discover_priority_universe(
    rows: Any, *, disabled_trade_mode: int = 0
) -> tuple[InstrumentDescriptor, ...]:
    """Select requested FX pairs, XAU/XAG and broker-listed crude oil.

    The exact broker symbol is preserved (suffixes/prefixes included). Crude
    classification requires explicit crude/WTI/Brent metadata; generic energy,
    fuel oil and natural gas labels are not sufficient.
    """
    if rows is None:
        raise ValueError("MT5 symbol catalog is unavailable")
    found: dict[str, InstrumentDescriptor] = {}
    pair_to_canonical = {pair: f"{pair[0]}{pair[1]}" for pair in PRIORITY_FX_PAIRS}
    for row in rows:
        symbol = _text(row, "name")
        if not symbol:
            continue
        try:
            mode = int(getattr(row, "trade_mode", disabled_trade_mode))
        except (TypeError, ValueError):
            continue
        if mode == disabled_trade_mode:
            continue
        base = _text(row, "currency_base").upper()
        quote = _text(row, "currency_profit").upper()
        path = _text(row, "path")
        desc = _text(row, "description")
        searchable = f"{symbol} {path} {desc}".casefold()
        pair = (base, quote)
        if pair in pair_to_canonical:
            asset_class, canonical = "FX", pair_to_canonical[pair]
        elif base in METAL_BASES and quote == "USD":
            asset_class, canonical = "METAL", f"{base}USD"
        elif any(term in searchable for term in CRUDE_OIL_TERMS):
            asset_class, canonical = "ENERGY", "CRUDE_OIL"
        else:
            continue
        descriptor = InstrumentDescriptor(
            symbol, asset_class, base, quote, path, mode, canonical
        )
        prior = found.get(symbol)
        if prior is not None and prior != descriptor:
            raise ValueError(f"conflicting MT5 metadata for symbol {symbol}")
        found[symbol] = descriptor
    return tuple(
        sorted(
            found.values(),
            key=lambda item: (item.asset_class, item.canonical, item.symbol),
        )
    )
