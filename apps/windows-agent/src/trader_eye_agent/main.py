"""Windows Agent read-only supervised entry point."""

from __future__ import annotations

import base64
from dataclasses import asdict
import binascii
import json
import os
import signal
import sys
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from trader_eye_agent.analysis_provider_bundle import build_analysis_provider_bundle
from trader_eye_agent.cloud_client import (
    CloudSnapshotSender,
    CloudSyncError,
    SQLiteRequestSequenceStore,
    build_cloud_snapshot_payload,
)
from trader_eye_agent.local_state.policy_cache import LocalPolicyCache
from trader_eye_agent.mt5.adapter import MetaTrader5ReadOnlyAdapter
from trader_eye_agent.runtime import ReadOnlyAgentRuntime
from trader_eye_risk.broker_evidence import load_broker_evidence_registry
from trader_eye_domain.market_data import BarTimeframe
from trader_eye_domain.regime import RegimeThresholds
from trader_eye_agent.supervisor import run_supervised
from trader_eye_persistence.bar_store import SQLiteOHLCBarStore
from trader_eye_persistence.decision_trace_store import SQLiteDecisionTraceStore
from trader_eye_persistence.history_store import SQLiteBrokerHistoryStore
from trader_eye_persistence.risk_day_state import SQLiteRiskDayStateStore
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal
from trader_eye_reconciliation.execution_state import ExecutionStateStore


def main() -> int:
    if os.name != "nt":
        print("Trader Eye Windows Agent must run on Windows.", file=sys.stderr)
        return 2
    mode = os.getenv("TRADER_EYE_MODE", "READ_ONLY").strip().upper()
    if mode != "READ_ONLY":
        print("This build supports READ_ONLY mode only; refusing to start.", file=sys.stderr)
        return 3

    symbols = tuple(
        item.strip().upper()
        for item in os.getenv("TRADER_EYE_SYMBOLS", "EURUSD").split(",")
        if item.strip()
    )
    interval_seconds = float(os.getenv("TRADER_EYE_AGENT_INTERVAL_SECONDS", "15"))
    max_backoff_seconds = float(os.getenv("TRADER_EYE_AGENT_MAX_BACKOFF_SECONDS", "60"))
    journal_path = Path(os.getenv("TRADER_EYE_JOURNAL", "runtime/agent-journal.sqlite3"))
    execution_state_path = Path(
        os.getenv("TRADER_EYE_EXECUTION_STATE_DB", "runtime/execution-state.sqlite3")
    )
    decision_trace_path = Path(
        os.getenv("TRADER_EYE_DECISION_TRACE_DB", "runtime/decision-traces.sqlite3")
    )
    risk_state_path = Path(
        os.getenv("TRADER_EYE_RISK_DAY_STATE_DB", "runtime/risk-day-state.sqlite3")
    )
    history_store_path = Path(os.getenv("TRADER_EYE_HISTORY_DB", "runtime/broker-history.sqlite3"))
    raw_history_start = os.getenv("TRADER_EYE_HISTORY_START_UTC", "").strip()
    history_start = (
        datetime.fromisoformat(raw_history_start.replace("Z", "+00:00"))
        if raw_history_start
        else None
    )
    history_confirmed = (
        os.getenv("TRADER_EYE_HISTORY_COVERAGE_CONFIRMED", "false").strip().lower() == "true"
    )
    history_refresh_seconds = int(os.getenv("TRADER_EYE_HISTORY_REFRESH_SECONDS", "60"))
    raw_bar_timeframes = os.getenv("TRADER_EYE_BAR_TIMEFRAMES", "M5,M15,H1")
    try:
        bar_timeframes = tuple(
            BarTimeframe(item.strip().upper())
            for item in raw_bar_timeframes.split(",")
            if item.strip()
        )
        bar_history_days = int(os.getenv("TRADER_EYE_BAR_HISTORY_DAYS", "30"))
        if not 1 <= bar_history_days <= 365:
            raise ValueError("TRADER_EYE_BAR_HISTORY_DAYS must be between 1 and 365")
    except ValueError as exc:
        print(f"Invalid OHLC history configuration: {exc}", file=sys.stderr)
        return 6
    bar_history_start = datetime.now(timezone.utc) - timedelta(days=bar_history_days)
    regime_thresholds: dict[str, RegimeThresholds] = {}
    raw_regime_thresholds = os.getenv("TRADER_EYE_REGIME_THRESHOLDS_JSON", "").strip()
    if raw_regime_thresholds:
        try:
            configured = json.loads(raw_regime_thresholds)
            if not isinstance(configured, dict):
                raise ValueError("regime thresholds must be a JSON object")
            for series_key, values in configured.items():
                if not isinstance(series_key, str) or not isinstance(values, dict):
                    raise ValueError("each regime entry must map SERIES_KEY to an object")
                regime_thresholds[series_key.upper()] = RegimeThresholds(
                    lookback=int(values["lookback"]),
                    minimum_bars=int(values["minimum_bars"]),
                    trending_adx=Decimal(str(values["trending_adx"])),
                    ranging_adx=Decimal(str(values["ranging_adx"])),
                    trending_efficiency=Decimal(str(values["trending_efficiency"])),
                    high_volatility_atr_fraction=Decimal(
                        str(values["high_volatility_atr_fraction"])
                    ),
                    breakout_atr_expansion_ratio=Decimal(
                        str(values["breakout_atr_expansion_ratio"])
                    ),
                )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            print(f"Invalid per-series regime calibration: {exc}", file=sys.stderr)
            return 7
    bar_store_path = Path(os.getenv("TRADER_EYE_BAR_HISTORY_DB", "runtime/ohlc-bars.sqlite3"))
    raw_policy_key = os.getenv("TRADER_EYE_POLICY_VERIFY_KEY_B64", "").strip()
    policy_cache = None
    if raw_policy_key:
        try:
            policy_public_key = base64.b64decode(raw_policy_key, validate=True)
            if len(policy_public_key) != 32:
                raise ValueError("Ed25519 policy verification key must contain exactly 32 bytes")
            policy_cache = LocalPolicyCache(
                Path(os.getenv("TRADER_EYE_POLICY_CACHE", "runtime/risk-policy.json")),
                policy_public_key,
            )
        except (ValueError, binascii.Error) as exc:
            print(f"Invalid policy verification key configuration: {exc}", file=sys.stderr)
            return 5

    cloud_url = os.getenv("TRADER_EYE_CLOUD_URL", "").strip()
    agent_id = os.getenv("TRADER_EYE_AGENT_ID", "").strip()
    encoded_key = os.getenv("TRADER_EYE_AGENT_HMAC_KEY_B64", "").strip()
    if cloud_url and not encoded_key:
        try:
            from trader_eye_agent.secret_store import get_secret

            encoded_key = get_secret("cloud-agent-hmac") or ""
        except Exception as exc:
            print(
                f"Cloud Agent credential store is unavailable: {type(exc).__name__}",
                file=sys.stderr,
            )
            return 4
    if cloud_url and (not agent_id or not encoded_key):
        print("Cloud Core URL is set but agent identity/HMAC key is missing.", file=sys.stderr)
        return 4

    stop_event = threading.Event()

    def request_stop(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)

    journal = SQLiteEventJournal(journal_path)
    try:
        with (
            ExecutionStateStore(execution_state_path) as execution_state_store,
            SQLiteRiskDayStateStore(risk_state_path) as risk_day_state_store,
            SQLiteBrokerHistoryStore(history_store_path) as history_store,
            SQLiteOHLCBarStore(bar_store_path) as bar_store,
        ):
            # The local trace store is mandatory for any future eligibility decision.
            decision_trace_store = SQLiteDecisionTraceStore(decision_trace_path)
            evidence_file = os.getenv("TRADER_EYE_BROKER_EVIDENCE_FILE", "").strip()
            evidence_sha256 = os.getenv("TRADER_EYE_BROKER_EVIDENCE_SHA256", "").strip()
            broker_evidence_registry = None
            if bool(evidence_file) != bool(evidence_sha256):
                raise ValueError(
                    "TRADER_EYE_BROKER_EVIDENCE_FILE and "
                    "TRADER_EYE_BROKER_EVIDENCE_SHA256 must be configured together"
                )
            if evidence_file and evidence_sha256:
                broker_evidence_registry = load_broker_evidence_registry(
                    Path(evidence_file), evidence_sha256
                )
            analysis_provider_bundle = build_analysis_provider_bundle()
            print(
                "Analysis provider qualification: "
                + "; ".join(analysis_provider_bundle.qualification_summary)
            )
            runtime = ReadOnlyAgentRuntime(
                MetaTrader5ReadOnlyAdapter(),
                journal,
                symbols,
                execution_state_store,
                risk_day_state_store=risk_day_state_store,
                history_store=history_store,
                policy_cache=policy_cache,
                history_start_utc=history_start,
                history_coverage_confirmed=history_confirmed,
                history_refresh_interval_seconds=history_refresh_seconds,
                bar_store=bar_store,
                bar_timeframes=bar_timeframes,
                bar_history_start_utc=bar_history_start,
                regime_thresholds=regime_thresholds,
                decision_trace_store=decision_trace_store,
                broker_evidence_registry=broker_evidence_registry,
                analysis_provider_bundle=analysis_provider_bundle,
            )
            sender: CloudSnapshotSender | None = None

            def handle_snapshot(snapshot: dict[str, Any]) -> None:
                report = snapshot["broker_reconciliation"]
                print(
                    f"READ_ONLY snapshot: {len(snapshot['positions'])} positions, "
                    f"{len(snapshot['orders'])} pending orders; "
                    f"reconciliation={report['status']} ({len(report['issues'])} issues); "
                    f"history_complete={snapshot['history_complete']}."
                )
                if sender is not None:
                    receipt = sender.send(build_cloud_snapshot_payload(snapshot))
                    print(
                        f"Cloud snapshot accepted: HTTP {receipt.status_code}, "
                        f"sequence {receipt.sequence}."
                    )
                    account_key = f"{snapshot['account']['server']}|{snapshot['account']['login']}"
                    cloud_bars: list[dict[str, Any]] = []
                    bar_end = datetime.now(timezone.utc)
                    for symbol in symbols:
                        for timeframe in bar_timeframes:
                            stored_bars = bar_store.load(
                                account_key, symbol, timeframe, bar_history_start, bar_end
                            )
                            for bar in stored_bars:
                                record = asdict(bar)
                                record["timeframe"] = bar.timeframe.value
                                record["open_time_utc"] = bar.open_time_utc.isoformat()
                                record["captured_at_utc"] = bar.captured_at_utc.isoformat()
                                for price_field in ("open", "high", "low", "close"):
                                    record[price_field] = str(record[price_field])
                                cloud_bars.append(record)
                    if cloud_bars:
                        bar_receipt = sender.sync_market_bars(
                            account=snapshot["account"], bars=cloud_bars
                        )
                        print(
                            f"Cloud OHLC sync: {bar_receipt['sent']} new bars sent "
                            f"across {bar_receipt['series']} series."
                        )

            def handle_error(exc: Exception) -> None:
                if isinstance(exc, CloudSyncError):
                    print(
                        f"Cloud sync not confirmed; local journal preserved: {exc}", file=sys.stderr
                    )
                else:
                    print(
                        f"Agent cycle failed; retrying in SAFE_HOLD: {type(exc).__name__}: {exc}",
                        file=sys.stderr,
                    )

            if not cloud_url:
                print("Cloud Core is not configured; snapshots remain in the local journal.")
                sender = None
                run_supervised(
                    runtime,
                    stop_event=stop_event,
                    on_snapshot=handle_snapshot,
                    on_error=handle_error,
                    interval_seconds=interval_seconds,
                    max_backoff_seconds=max_backoff_seconds,
                )
            else:
                secret = CloudSnapshotSender.secret_from_base64(encoded_key)
                sequence_path = Path(
                    os.getenv(
                        "TRADER_EYE_SEQUENCE_DB",
                        str(journal_path.with_name("agent-sequence.sqlite3")),
                    )
                )
                with SQLiteRequestSequenceStore(sequence_path) as sequences:
                    sender = CloudSnapshotSender(
                        base_url=cloud_url,
                        agent_id=agent_id,
                        hmac_secret=secret,
                        sequence_store=sequences,
                    )
                    run_supervised(
                        runtime,
                        stop_event=stop_event,
                        on_snapshot=handle_snapshot,
                        on_error=handle_error,
                        interval_seconds=interval_seconds,
                        max_backoff_seconds=max_backoff_seconds,
                    )
        print("Trader Eye Windows Agent stopped cleanly.")
        return 0
    except Exception as exc:
        print(f"Agent startup failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        journal.close()


if __name__ == "__main__":
    raise SystemExit(main())
