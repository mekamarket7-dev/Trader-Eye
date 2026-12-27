#!/usr/bin/env python3
"""Collect raw JustMarkets MT5 cost/session evidence without creating a qualified profile.

Run only on the Windows machine with the logged-in JustMarkets Demo terminal.
The report deliberately marks latency, slippage and UTC session conversion as
unqualified; it never invents those values or writes the trusted registry.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any


def _value(item: Any, name: str, default: Any = None) -> Any:
    value = getattr(item, name, default)
    if isinstance(value, float):
        return str(Decimal(str(value)))
    if isinstance(value, (int, str, bool)) or value is None:
        return value
    return str(value)


def _history_or_empty(mt5: Any, result: Any, operation: str) -> tuple[Any, ...]:
    if result is not None:
        return tuple(result)
    error = mt5.last_error()
    success_code = getattr(mt5, "RES_S_OK", 1)
    if error and error[0] != success_code:
        raise RuntimeError(f"MT5 {operation} failed: {error}")
    return ()


def _session_observations(mt5: Any, symbol: str) -> list[dict[str, Any]]:
    lookup = getattr(mt5, "symbol_info_session_trade", None)
    if lookup is None:
        return []
    result = []
    for weekday in range(7):
        for session_index in range(12):
            try:
                session = lookup(symbol, weekday, session_index)
            except Exception as exc:
                result.append({
                    "weekday": weekday,
                    "session_index": session_index,
                    "error": type(exc).__name__,
                })
                break
            if session is None:
                break
            result.append({
                "weekday": weekday,
                "session_index": session_index,
                "raw_session": repr(session),
            })
    return result


def collect(
    symbols: tuple[str, ...], days: int, expected_server: str
) -> dict[str, Any]:
    try:
        import MetaTrader5 as mt5
    except ImportError as exc:
        raise RuntimeError(
            "Install MetaTrader5 on Windows in the agent environment"
        ) from exc

    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        account = mt5.account_info()
        terminal = mt5.terminal_info()
        if account is None or terminal is None or not bool(terminal.connected):
            raise RuntimeError("MT5 terminal/account is not connected")
        if str(account.server) != expected_server:
            raise RuntimeError(
                f"Expected server {expected_server!r}, connected to {account.server!r}"
            )
        if str(account.currency).upper() != "USD":
            raise RuntimeError(
                f"Expected USD account currency, got {account.currency!r}"
            )

        end = datetime.now(timezone.utc)
        start = end - timedelta(days=days)
        result: dict[str, Any] = {
            "schema": "trader-eye.justmarkets-raw-evidence.v1",
            "captured_at_utc": end.isoformat(),
            "broker_server": str(account.server),
            "account_currency": str(account.currency),
            "account_type": "DEMO",
            "account_login_included": False,
            "history_window": {
                "start_utc": start.isoformat(),
                "end_utc": end.isoformat(),
                "days": days,
            },
            "symbols": {},
            "qualification": {
                "qualified_registry_written": False,
                "execution_latency": (
                    "NOT_QUALIFIED; broker order lifecycle timestamps are only "
                    "candidate observations, not client-to-fill latency"
                ),
                "slippage": (
                    "CANDIDATE_HISTORICAL_COMPARISONS_ONLY; review MT5 order/deal "
                    "semantics before calibration"
                ),
                "session_timezone": (
                    "UNQUALIFIED; raw MT5 session values retained without UTC/DST "
                    "conversion"
                ),
                "swap_model": (
                    "OBSERVATIONS_ONLY; direction, holding duration and rollover "
                    "schedule require review"
                ),
                "commission_model": (
                    "OBSERVATIONS_ONLY; deal-level commission samples are not a "
                    "broker tariff"
                ),
            },
            "safety": {
                "order_send_called": False,
                "order_modify_called": False,
                "order_close_called": False,
                "trade_requests_performed": False,
            },
        }
        for symbol in symbols:
            info = mt5.symbol_info(symbol)
            if info is None:
                raise RuntimeError(
                    f"MT5 symbol_info({symbol}) failed: {mt5.last_error()}"
                )
            tick_started = time.perf_counter()
            tick = mt5.symbol_info_tick(symbol)
            read_latency_ms = round((time.perf_counter() - tick_started) * 1000, 3)
            if tick is None:
                raise RuntimeError(
                    f"MT5 quote unavailable for {symbol}: {mt5.last_error()}"
                )
            deals = _history_or_empty(
                mt5, mt5.history_deals_get(start, end), "history_deals_get"
            )
            orders = _history_or_empty(
                mt5, mt5.history_orders_get(start, end), "history_orders_get"
            )
            symbol_deals = [
                deal for deal in deals if str(getattr(deal, "symbol", "")) == symbol
            ]
            symbol_orders = [
                order for order in orders if str(getattr(order, "symbol", "")) == symbol
            ]
            orders_by_ticket = {int(order.ticket): order for order in symbol_orders}
            fill_comparisons = []
            for deal in symbol_deals:
                order = orders_by_ticket.get(int(getattr(deal, "order", 0) or 0))
                if order is None or Decimal(str(info.point)) <= 0:
                    continue
                deal_type = int(getattr(deal, "type", -1))
                if deal_type == int(getattr(mt5, "DEAL_TYPE_BUY", -100)):
                    side = "BUY"
                    adverse_points = (
                        Decimal(str(deal.price)) - Decimal(str(order.price_open))
                    ) / Decimal(str(info.point))
                elif deal_type == int(getattr(mt5, "DEAL_TYPE_SELL", -101)):
                    side = "SELL"
                    adverse_points = (
                        Decimal(str(order.price_open)) - Decimal(str(deal.price))
                    ) / Decimal(str(info.point))
                else:
                    continue
                setup_msc = int(getattr(order, "time_setup_msc", 0) or 0)
                done_msc = int(getattr(order, "time_done_msc", 0) or 0)
                fill_comparisons.append({
                    "side": side,
                    "volume_lots": str(Decimal(str(deal.volume))),
                    "order_price_open": str(Decimal(str(order.price_open))),
                    "deal_fill_price": str(Decimal(str(deal.price))),
                    "candidate_adverse_slippage_points": str(adverse_points),
                    "order_setup_time_msc": setup_msc,
                    "order_done_time_msc": done_msc,
                    "broker_order_lifecycle_ms": (
                        done_msc - setup_msc
                        if setup_msc > 0 and done_msc >= setup_msc
                        else None
                    ),
                    "qualification": (
                        "CANDIDATE_ONLY; verify market-order semantics "
                        "and order/deal linkage"
                    ),
                })
            commission_total = sum(
                (Decimal(str(getattr(deal, "commission", 0))) for deal in symbol_deals),
                Decimal("0"),
            )
            swap_total = sum(
                (Decimal(str(getattr(deal, "swap", 0))) for deal in symbol_deals),
                Decimal("0"),
            )
            volume_total = sum(
                (Decimal(str(getattr(deal, "volume", 0))) for deal in symbol_deals),
                Decimal("0"),
            )
            result["symbols"][symbol] = {
                "description": str(getattr(info, "description", "")),
                "path": str(getattr(info, "path", "")),
                "currency_base": str(getattr(info, "currency_base", "")),
                "currency_profit": str(getattr(info, "currency_profit", "")),
                "currency_margin": str(getattr(info, "currency_margin", "")),
                "digits": _value(info, "digits"),
                "point": _value(info, "point"),
                "trade_tick_size": _value(info, "trade_tick_size"),
                "trade_tick_value": _value(info, "trade_tick_value"),
                "trade_tick_value_loss": _value(info, "trade_tick_value_loss"),
                "trade_tick_value_profit": _value(info, "trade_tick_value_profit"),
                "trade_contract_size": _value(info, "trade_contract_size"),
                "volume_min": _value(info, "volume_min"),
                "volume_max": _value(info, "volume_max"),
                "volume_step": _value(info, "volume_step"),
                "trade_mode": _value(info, "trade_mode"),
                "spread_points": _value(info, "spread"),
                "spread_float": _value(info, "spread_float"),
                "swap_long": _value(info, "swap_long"),
                "swap_short": _value(info, "swap_short"),
                "swap_mode": _value(info, "swap_mode"),
                "swap_rollover3days": _value(info, "swap_rollover3days"),
                "quote": {
                    "bid": str(Decimal(str(tick.bid))),
                    "ask": str(Decimal(str(tick.ask))),
                    "time_msc": int(tick.time_msc),
                    "terminal_read_latency_ms": read_latency_ms,
                },
                "deal_observations": {
                    "sample_count": len(symbol_deals),
                    "matched_order_deal_comparisons": len(fill_comparisons),
                    "candidate_fill_comparisons": fill_comparisons,
                    "volume_sum_lots": str(volume_total),
                    "commission_sum_account_currency": str(commission_total),
                    "swap_sum_account_currency": str(swap_total),
                    "fee_sum_account_currency": str(
                        sum(
                            (
                                Decimal(str(getattr(deal, "fee", 0)))
                                for deal in symbol_deals
                            ),
                            Decimal("0"),
                        )
                    ),
                },
                "raw_trade_sessions": _session_observations(mt5, symbol),
            }
        canonical = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
        result["report_sha256"] = hashlib.sha256(canonical).hexdigest()
        result["source_ids"] = [
            f"mt5-read-only-terminal:{result['captured_at_utc']}"
        ]
        return result
    finally:
        mt5.shutdown()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--symbols", required=True, help="Exact MT5 symbols, comma-separated"
    )
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--output", default="runtime/justmarkets-raw-evidence.json")
    parser.add_argument(
        "--expected-server",
        default=os.getenv("TRADER_EYE_EXPECTED_MT5_SERVER", "JustMarkets-Demo"),
    )
    args = parser.parse_args()
    if not 1 <= args.days <= 365:
        parser.error("--days must be between 1 and 365")
    symbols = tuple(dict.fromkeys(
        item.strip().upper() for item in args.symbols.split(",") if item.strip()
    ))
    if not symbols:
        parser.error("at least one exact broker symbol is required")
    try:
        report = collect(symbols, args.days, args.expected_server)
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Raw evidence saved to {destination}")
        print(f"SHA-256: {report['report_sha256']}")
        print("QUALIFICATION: NOT READY — review source data and resolve explicit gaps.")
        return 0
    except Exception as exc:
        print(
            f"Evidence collection failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
