"""Windows Agent read-only entry point."""

import os
import sys
from datetime import datetime
from pathlib import Path

from trader_eye_agent.cloud_client import (
    CloudSnapshotSender,
    CloudSyncError,
    SQLiteRequestSequenceStore,
    build_cloud_snapshot_payload,
)
from trader_eye_agent.mt5.adapter import MetaTrader5ReadOnlyAdapter
from trader_eye_agent.runtime import ReadOnlyAgentRuntime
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
    journal_path = Path(os.getenv("TRADER_EYE_JOURNAL", "runtime/agent-journal.sqlite3"))
    journal = SQLiteEventJournal(journal_path)
    try:
        journal.verify_integrity()
        execution_state_path = Path(
            os.getenv("TRADER_EYE_EXECUTION_STATE_DB", "runtime/execution-state.sqlite3")
        )
        risk_state_path = Path(
            os.getenv("TRADER_EYE_RISK_DAY_STATE_DB", "runtime/risk-day-state.sqlite3")
        )
        raw_history_start = os.getenv("TRADER_EYE_HISTORY_START_UTC", "").strip()
        history_start = (
            datetime.fromisoformat(raw_history_start.replace("Z", "+00:00"))
            if raw_history_start else None
        )
        history_confirmed = (
            os.getenv("TRADER_EYE_HISTORY_COVERAGE_CONFIRMED", "false").strip().lower() == "true"
        )
        with (
            ExecutionStateStore(execution_state_path) as execution_state_store,
            SQLiteRiskDayStateStore(risk_state_path) as risk_day_state_store,
        ):
            runtime = ReadOnlyAgentRuntime(
                MetaTrader5ReadOnlyAdapter(), journal, symbols, execution_state_store,
                risk_day_state_store=risk_day_state_store,
                history_start_utc=history_start,
                history_coverage_confirmed=history_confirmed,
            )
            snapshot = runtime.capture_once()
        print(
            f"READ_ONLY snapshot captured: {len(snapshot['positions'])} positions, "
            f"{len(snapshot['orders'])} pending orders."
        )
        broker_report = snapshot["broker_reconciliation"]
        print(
            f"Broker reconciliation: {broker_report['status']} "
            f"({len(broker_report['issues'])} issues)."
        )
        cloud_url = os.getenv("TRADER_EYE_CLOUD_URL", "").strip()
        if not cloud_url:
            print("Cloud Core is not configured; snapshot remains in the local journal.")
            return 0
        agent_id = os.getenv("TRADER_EYE_AGENT_ID", "").strip()
        encoded_key = os.getenv("TRADER_EYE_AGENT_HMAC_KEY_B64", "").strip()
        if not agent_id or not encoded_key:
            raise ValueError("Cloud Core URL is set but agent identity/HMAC key is missing")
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
            receipt = sender.send(build_cloud_snapshot_payload(snapshot))
        print(f"Cloud snapshot accepted: HTTP {receipt.status_code}, sequence {receipt.sequence}.")
        return 0
    except CloudSyncError as exc:
        print(f"Cloud sync not confirmed; local journal preserved: {exc}", file=sys.stderr)
        return 4
    except Exception as exc:
        print(f"Agent entered SAFE_HOLD: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        journal.close()


if __name__ == "__main__":
    raise SystemExit(main())
