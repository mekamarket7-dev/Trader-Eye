"""Windows Agent read-only entry point."""

import os
import sys
from pathlib import Path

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
        return 0
    except Exception as exc:
        print(f"Agent entered SAFE_HOLD: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        journal.close()


if __name__ == "__main__":
    raise SystemExit(main())
