# JustMarkets Demo — focused instrument scope

## Broker profile
- Broker: JustMarkets
- MT5 server: `JustMarkets-Demo`
- Account type: Standard
- Deposit currency: USD
- Displayed leverage: 1:1000
- Mode: read-only discovery and qualification; no trade requests.

Credentials and account login must remain outside this public repository and outside chat.

## Instruments in scope

The system intentionally does not scan or trade every available FX/CFD symbol. Its initial research universe is:

### FX priority pairs
- EUR/USD
- GBP/USD
- USD/JPY
- USD/CHF
- USD/CAD
- AUD/USD
- NZD/USD
- EUR/GBP
- GBP/JPY
- EUR/JPY
- AUD/JPY

The first five named by the operator are explicitly included. The additional pairs are a limited shortlist of commonly traded major/cross pairs, not a guarantee of current liquidity.

### Metals
- XAU/USD (Gold)
- XAG/USD (Silver)

### Energy
- Crude oil only, where the broker exposes an identifiable WTI and/or Brent instrument. Both may be listed if available. Natural gas and other energy products are excluded.

## Broker-native mapping
The connected MT5 terminal's symbol metadata is authoritative. The implementation preserves exact broker symbol names and suffixes, maps the selected currency pairs using base/profit currencies, selects XAU/XAG quoted in USD, and identifies crude oil from broker symbol/path/description metadata. It excludes disabled symbols and all unrequested pairs.

The canonical label (for example `EURUSD` or `CRUDE_OIL`) is separate from the actual broker symbol (which may contain a suffix). No symbol name is invented if the broker catalog does not expose it.

## Liquidity is measured, not assumed
A shortlist is only an initial universe. Before a symbol becomes eligible for a strategy, Trader Eye must evaluate its live spread, spread relative to ATR, tick activity, quote freshness, session, slippage observations, trading hours, contract size, tick size/value, volume limits, margin, swaps, and commissions where available. A symbol can be on the shortlist and still be rejected at a particular time.

High liquidity does not guarantee profitability. Strategy promotion requires out-of-sample and walk-forward evidence after realistic costs, drawdown controls, and risk limits.

## Local read-only inspection
With the Demo terminal logged in on Windows:

```powershell
python -m pip install -e ".[mt5]"
python scripts/inspect_mt5_universe.py
```

The command validates the expected server and USD account currency, then prints the focused catalog. It does not submit, modify, or close orders.

The actual JustMarkets symbol catalog, specifications, quotes, and historical bars still require a local terminal connection. CI fixtures do not prove live broker availability.
