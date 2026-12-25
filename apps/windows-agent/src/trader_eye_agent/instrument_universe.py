"""Broker-native instrument classification for FX and precious metals."""
from dataclasses import dataclass
from typing import Any

METAL_CODES = frozenset({"XAU", "XAG", "XPT", "XPD"})
FIAT_CODES = frozenset({
    "AED", "ARS", "AUD", "BDT", "BGN", "BHD", "BRL", "CAD", "CHF", "CLP",
    "CNY", "CNH", "COP", "CZK", "DKK", "DZD", "EGP", "EUR", "GBP", "GEL",
    "HKD", "HUF", "IDR", "ILS", "INR", "ISK", "JOD", "JPY", "KES", "KRW",
    "KWD", "KZT", "MAD", "MXN", "MYR", "NGN", "NOK", "NZD", "OMR", "PEN",
    "PHP", "PKR", "PLN", "QAR", "RON", "RSD", "RUB", "SAR", "SEK", "SGD",
    "THB", "TND", "TRY", "TWD", "UAH", "UGX", "USD", "VND", "ZAR",
})
METAL_TERMS = ("gold", "silver", "platinum", "palladium", "precious metal", "metals")


@dataclass(frozen=True, slots=True)
class InstrumentDescriptor:
    symbol: str
    asset_class: str
    currency_base: str
    currency_profit: str
    path: str
    trade_mode: int


def classify_instrument(row: Any, *, disabled_trade_mode: int = 0) -> InstrumentDescriptor | None:
    """Classify using broker metadata; preserve exact symbol suffixes and prefixes."""
    symbol = str(getattr(row, "name", "") or "").strip()
    if not symbol:
        return None
    try:
        trade_mode = int(getattr(row, "trade_mode", disabled_trade_mode))
    except (TypeError, ValueError):
        return None
    if trade_mode == disabled_trade_mode:
        return None
    base = str(getattr(row, "currency_base", "") or "").strip().upper()
    quote = str(getattr(row, "currency_profit", "") or "").strip().upper()
    path = str(getattr(row, "path", "") or "").strip()
    description = str(getattr(row, "description", "") or "").strip()
    searchable = f"{path} {description}".casefold()
    is_metal = base in METAL_CODES or any(term in searchable for term in METAL_TERMS)
    if is_metal:
        asset_class = "METAL"
    elif (
        base in FIAT_CODES and quote in FIAT_CODES and base != quote
    ):
        asset_class = "FX"
    else:
        return None
    return InstrumentDescriptor(symbol, asset_class, base, quote, path, trade_mode)


def discover_fx_and_metals(rows: Any, *, disabled_trade_mode: int = 0) -> tuple[InstrumentDescriptor, ...]:
    """Return stable, deduplicated broker-listed FX and precious metals."""
    if rows is None:
        raise ValueError("MT5 symbol catalog is unavailable")
    discovered: dict[str, InstrumentDescriptor] = {}
    for row in rows:
        descriptor = classify_instrument(row, disabled_trade_mode=disabled_trade_mode)
        if descriptor is None:
            continue
        previous = discovered.get(descriptor.symbol)
        if previous is not None and previous != descriptor:
            raise ValueError(f"conflicting MT5 metadata for symbol {descriptor.symbol}")
        discovered[descriptor.symbol] = descriptor
    return tuple(discovered[name] for name in sorted(discovered))
