"""Print the connected MT5 account's priority instrument catalog (read-only)."""

from __future__ import annotations

import json
import os
import sys

from trader_eye_agent.mt5.adapter import MetaTrader5ReadOnlyAdapter


def main() -> int:
    adapter = MetaTrader5ReadOnlyAdapter()
    try:
        adapter.connect()
        account = adapter.account_snapshot()
        expected_server = os.getenv(
            "TRADER_EYE_EXPECTED_MT5_SERVER", "JustMarkets-Demo"
        ).strip()
        expected_currency = os.getenv(
            "TRADER_EYE_EXPECTED_ACCOUNT_CURRENCY", "USD"
        ).strip().upper()
        if account.server != expected_server:
            raise RuntimeError(
                "Connected MT5 server does not match the configured Demo server"
            )
        if account.currency.upper() != expected_currency:
            raise RuntimeError(
                "Connected MT5 deposit currency does not match the configured currency"
            )
        symbols = adapter.discover_fx_and_metals()
        print(
            json.dumps(
                {
                    "broker_server": account.server,
                    "account_currency": account.currency,
                    "account_leverage": account.leverage,
                    "mode": "READ_ONLY",
                    "symbol_count": len(symbols),
                    "symbols": [
                        {
                            "symbol": item.symbol,
                            "canonical": item.canonical,
                            "asset_class": item.asset_class,
                            "currency_base": item.currency_base,
                            "currency_profit": item.currency_profit,
                            "path": item.path,
                            "trade_mode": item.trade_mode,
                        }
                        for item in symbols
                    ],
                },
                indent=2,
            )
        )
        return 0
    except Exception as exc:
        print(
            f"MT5 symbol inspection failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1
    finally:
        adapter.close()


if __name__ == "__main__":
    raise SystemExit(main())
