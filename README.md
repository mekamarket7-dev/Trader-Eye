# Trader Eye

Risk-first hybrid trading platform. The current executable vertical slice is the Windows Agent's **read-only MT5 observation path**, deterministic position observation/reconciliation primitives, and a durable local journal.

## Safety posture

- Default mode: READ_ONLY.
- This release contains no order-send, modify, close or delete operation.
- MT5/broker remains authoritative for account, order and position state.
- A failed connection or incomplete snapshot is not reported as healthy.
- No strategy, model or analysis component can access the broker adapter directly.
- Live trading remains prohibited until all prior acceptance gates pass and the owner explicitly approves it.

## Repository status

Phase 0 foundation and CI gates are verified. Windows/MT5 read-only integration and continuity/reconciliation are still in progress. See `docs/21_PHASE_STATUS.md` for evidence and remaining acceptance criteria.

## Windows Agent quick start

On the Windows machine where the MetaTrader 5 desktop terminal is installed and logged in:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[mt5]"
$env:TRADER_EYE_MODE = "READ_ONLY"
$env:TRADER_EYE_SYMBOLS = "EURUSD,GBPUSD"
$env:TRADER_EYE_JOURNAL = ".\runtime\agent-journal.sqlite3"
python -m trader_eye_agent.main
```

The terminal must already be installed and connected. The adapter never logs in with credentials; it attaches to the locally running terminal session. Do not put broker passwords in environment files.

## Development checks

```bash
python -m pip install -e ".[dev]"
ruff format .
ruff check .
mypy packages/domain/src packages/contracts/src packages/risk-engine/src packages/persistence/src packages/position-management/src packages/reconciliation/src apps/windows-agent/src
pytest
python -m build
```

## Design and evidence

The diagrams in `docs/18_WORKFLOW_DESIGN.md` describe intended workflows. Implementation status is recorded separately and requires test or operational evidence. No source file or diagram alone proves readiness.
