#!/usr/bin/env python3
"""Run a read-only Windows/MT5 connectivity and history qualification drill."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter

from trader_eye_agent.mt5.adapter import MetaTrader5ReadOnlyAdapter
from trader_eye_domain.market_data import BarTimeframe


def qualify(
    symbols: tuple[str, ...],
    timeframes: tuple[BarTimeframe, ...],
    *,
    days: int,
    expected_server: str,
    expected_currency: str,
) -> dict[str, object]:
    adapter = MetaTrader5ReadOnlyAdapter()
    started = datetime.now(timezone.utc)
    report: dict[str, object] = {
        "schema": "trader-eye.mt5-read-only-qualification.v1",
        "started_at_utc": started.isoformat(),
        "expected_server": expected_server,
        "expected_currency": expected_currency,
        "symbols": {},
        "reconnect_drill": {},
        "safety": {
            "mode": "READ_ONLY",
            "order_send_called": False,
            "order_modify_called": False,
            "order_close_called": False,
            "trade_requests_performed": False,
        },
    }
    identity: tuple[int, str, str] | None = None
    end = datetime.now(timezone.utc)
    begin = end - timedelta(days=days)
    try:
        adapter.connect()
        account = adapter.account_snapshot()
        if account.server != expected_server:
            raise RuntimeError(
                "connected server "
                f"{account.server!r} differs from expected {expected_server!r}"
            )
        if account.currency.upper() != expected_currency.upper():
            raise RuntimeError(
                "account currency "
                f"{account.currency!r} differs from expected {expected_currency!r}"
            )
        identity = (account.login, account.server, account.currency)
        report["broker_server"] = account.server
        report["account_currency"] = account.currency
        report["account_login_included"] = False
        symbol_results: dict[str, object] = {}
        for symbol in symbols:
            spec = adapter.symbol_spec(symbol)
            quote_started = perf_counter()
            quote = adapter.quote(symbol)
            quote_read_ms = round((perf_counter() - quote_started) * 1000, 3)
            quote_age_ms = (
                int(datetime.now(timezone.utc).timestamp() * 1000) - quote.time_msc
            )
            if quote.ask <= quote.bid or quote.bid <= 0:
                raise RuntimeError(f"invalid bid/ask returned for {symbol}")
            if spec.point <= 0 or spec.tick_size <= 0 or spec.tick_value <= 0:
                raise RuntimeError(
                    f"missing point/tick/tick-value-loss specification for {symbol}"
                )
            bars_by_frame: dict[str, object] = {}
            for timeframe in timeframes:
                bars = adapter.history_bars(symbol, timeframe, begin, end)
                closed_bars = tuple(
                    item
                    for item in bars
                    if item.close_time_utc <= datetime.now(timezone.utc)
                )
                bars_by_frame[timeframe.value] = {
                    "count": len(closed_bars),
                    "first_open_utc": (
                        closed_bars[0].open_time_utc.isoformat()
                        if closed_bars
                        else None
                    ),
                    "last_close_utc": (
                        closed_bars[-1].close_time_utc.isoformat()
                        if closed_bars
                        else None
                    ),
                    "minimum_required": 35,
                    "ready_for_indicator_analysis": len(closed_bars) >= 35,
                }
            symbol_results[symbol] = {
                "digits": spec.digits,
                "point": str(spec.point),
                "tick_size": str(spec.tick_size),
                "tick_value_loss_account_currency": str(spec.tick_value),
                "contract_size": str(spec.contract_size),
                "volume_min": str(spec.volume_min),
                "volume_max": str(spec.volume_max),
                "volume_step": str(spec.volume_step),
                "bid": str(quote.bid),
                "ask": str(quote.ask),
                "spread_points": str((quote.ask - quote.bid) / spec.point),
                "quote_age_ms": quote_age_ms,
                "terminal_quote_read_latency_ms": quote_read_ms,
                "bars": bars_by_frame,
            }
        report["symbols"] = symbol_results
        adapter.close()
        reconnect_started = perf_counter()
        adapter.connect()
        reconnected_account = adapter.account_snapshot()
        reconnect_ms = round((perf_counter() - reconnect_started) * 1000, 3)
        reconnected_identity = (
            reconnected_account.login,
            reconnected_account.server,
            reconnected_account.currency,
        )
        if reconnected_identity != identity:
            raise RuntimeError(
                "account identity changed after terminal reinitialization"
            )
        report["reconnect_drill"] = {
            "terminal_shutdown_and_reinitialize": "PASS",
            "account_identity_stable": True,
            "reinitialize_latency_ms": reconnect_ms,
            "network_outage_recovery": "NOT_TESTED",
            "terminal_crash_recovery": "NOT_TESTED",
            "sleep_resume_recovery": "NOT_TESTED",
        }
        report["status"] = "PASS_READ_ONLY_CONNECTIVITY_ONLY"
        return report
    finally:
        adapter.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--symbols", required=True, help="Exact MT5 symbols, comma-separated"
    )
    parser.add_argument("--timeframes", default="M5,M15,H1")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument(
        "--expected-server",
        default=os.getenv("TRADER_EYE_EXPECTED_MT5_SERVER", "JustMarkets-Demo"),
    )
    parser.add_argument(
        "--expected-currency",
        default=os.getenv("TRADER_EYE_EXPECTED_ACCOUNT_CURRENCY", "USD"),
    )
    parser.add_argument("--output", default="runtime/mt5-read-only-qualification.json")
    args = parser.parse_args()
    if not 1 <= args.days <= 365:
        parser.error("--days must be between 1 and 365")
    symbols = tuple(
        dict.fromkeys(
            item.strip().upper()
            for item in args.symbols.split(",")
            if item.strip()
        )
    )
    try:
        timeframes = tuple(
            dict.fromkeys(
                BarTimeframe(item.strip().upper())
                for item in args.timeframes.split(",")
                if item.strip()
            )
        )
    except ValueError as exc:
        parser.error(str(exc))
    if not symbols or len(timeframes) < 2:
        parser.error("provide symbols and at least two supported timeframes")
    try:
        report = qualify(
            symbols,
            timeframes,
            days=args.days,
            expected_server=args.expected_server,
            expected_currency=args.expected_currency,
        )
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Read-only MT5 report saved to {destination}")
        print(f"Status: {report['status']}")
        print("Network outage, terminal crash and sleep-resume drills remain manual.")
        return 0
    except Exception as exc:
        print(f"MT5 qualification failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
