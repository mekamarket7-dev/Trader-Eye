"""Windows Agent read-only entry point."""

import os
import sys
from pathlib import Path

from trader_eye_agent.cloud_client import (
    CloudSnapshotSender,
    CloudSyncError,
    SQLiteRequestSequenceStore,
    build_cloud_snapshot_payload,
)
from trader_eye_agent.mt5.adapter import MetaTrader5ReadOnlyAdapter
from trader_eye_agent.runtime import ReadOnlyAgentRuntime
from trader_eye_persistence.sqlite_journal import SQLiteEventJournal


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
        runtime = ReadOnlyAgentRuntime(MetaTrader5ReadOnlyAdapter(), journal, symbols)
        snapshot = runtime.capture_once()
        print(
            f"READ_ONLY snapshot captured: {len(snapshot['positions'])} positions, "
            f"{len(snapshot['orders'])} pending orders."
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
