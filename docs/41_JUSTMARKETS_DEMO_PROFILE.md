# JustMarkets Demo qualification profile

## Broker profile captured from the supplied account details

- Broker: JustMarkets
- MT5 server: `JustMarkets-Demo`
- Account type: Standard
- Deposit currency: USD
- Displayed leverage: 1:1000
- Qualification mode: READ_ONLY first; Demo supervised qualification is a separate gate.

The MT5 login number and displayed balance are intentionally not stored in this public repository. The trading password, investor password, Supabase database URL, generated PostgreSQL password, and HMAC key must never be committed or pasted into chat.

## Instrument coverage

Trader Eye must support the complete FX and precious-metals catalog exposed by the connected JustMarkets MT5 server, not a hard-coded list of example symbols.

The adapter discovers broker-native symbols using MT5 `symbols_get()` metadata and classifies:
- FX pairs using broker-provided base/profit currency codes restricted to known fiat currency codes.
- Precious metals using XAU, XAG, XPT, XPD base codes and broker path/description metadata for Gold, Silver, Platinum, Palladium, or Metals.

The exact broker symbol is preserved, including any suffix/prefix (for example, a broker may expose a symbol with a suffix rather than the textbook EURUSD spelling). Disabled instruments are excluded. Crypto, indices, energies, and unrelated CFDs are not silently mixed into the FX/metals universe.

Examples supplied by the operator include EUR/USD, USD/JPY, XAU/USD, and XAG/USD. These are examples only; the broker catalog is authoritative for actual symbol names and availability.

## Read-only local qualification

After MT5 is installed on the Windows machine, the terminal is logged into the Demo account, and the repository is installed with the `[mt5]` extra, run:

```powershell
python -m pip install -e ".[mt5]"
python scripts/inspect_mt5_universe.py
```

The command prints broker server, deposit currency, leverage, and discovered symbol metadata. It deliberately omits the account login number and does not print credentials. It does not submit, modify, or close orders.

Save the output locally as a qualification artifact. Review:
1. The server matches `JustMarkets-Demo`.
2. The account currency is USD.
3. Expected FX pairs and metals appear under their actual broker symbol names.
4. No disabled symbols are included.
5. Each candidate has a valid quote, symbol specification, tick size, tick value, contract size, volume limits, and broker trade mode before it can enter risk evaluation.

## Remaining live qualification

A local Windows/MT5 terminal is required to prove the real broker catalog, quotes, contract specifications, and historical data. CI tests only validate deterministic classification against fixtures; they do not prove the actual JustMarkets server feed.

The Cloud Core principal still requires a local operator-run provisioning step using the Supabase direct PostgreSQL URL. Keep the account login number in that local command/secret bundle only. No production principal has been provisioned by this profile document.

Order submission remains disabled. Do not infer that the 1:1000 leverage is an acceptable risk setting; leverage is broker capacity, not a position-sizing recommendation. Risk policy must independently cap exposure, margin, drawdown, spread, and event risk.
