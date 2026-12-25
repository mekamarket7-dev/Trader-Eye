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

The 14-migration database schema now rebuilds on PostgreSQL 17, and all 14 migrations are recorded as applied to the production Supabase project. Migration 14 adds database-principal account isolation. Cloud Core still requires one provisioned PostgreSQL LOGIN principal and mapping per Agent, secret-manager configuration, deployment, and authenticated DEMO write/read/replay verification. Windows/MT5, broker qualification, strategies/OOS, and Demo execution remain incomplete. See `docs/21_PHASE_STATUS.md`.

## Windows Agent quick start

On the Windows machine where the MetaTrader 5 desktop terminal is installed and logged in:

```powershell
py -3.11 -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[mt5,policy,windows-secrets]"
$env:TRADER_EYE_MODE = "READ_ONLY"
$env:TRADER_EYE_SYMBOLS = "EURUSD,GBPUSD"
$env:TRADER_EYE_JOURNAL = ".\\runtime\\agent-journal.sqlite3"
$env:TRADER_EYE_EXECUTION_STATE_DB = ".\\runtime\\execution-state.sqlite3"
# Store the agent's own HMAC key in Windows Credential Manager:
# python -m trader_eye_agent.secret_store set cloud-agent-hmac
$env:TRADER_EYE_CLOUD_URL = "https://your-cloud-host"
$env:TRADER_EYE_AGENT_ID = "owner-windows-01"
$env:TRADER_EYE_SEQUENCE_DB = ".\\runtime\\agent-sequence.sqlite3"
# Install only the Ed25519 public verification key on Windows.
$env:TRADER_EYE_AGENT_INTERVAL_SECONDS = "15"
$env:TRADER_EYE_HISTORY_REFRESH_SECONDS = "60"
python -m trader_eye_agent.main
```

The Agent attaches to the locally running MT5 terminal; it does not log in with broker credentials. It captures read-only snapshots and keeps a durable local journal. Full-history attestation is opt-in and must only be enabled after verifying the terminal's complete history. Missing policy, history, day anchor, or fresh broker evidence keeps risk authorization in SAFE_HOLD. Task Scheduler scripts are provided but have not been exercised on the owner's Windows machine.

## Trusted Cloud Core → Supabase persistence

The `trader_eye` schema is private and not exposed through PostgREST. Migration 14, `20261225015257_enforce_database_principal_account_isolation`, is applied in production. The schema has 17 tables with RLS enabled. Each Agent must connect through its own PostgreSQL LOGIN principal; the shared `trader_eye_runtime` role remains NOLOGIN and is no longer a member of `trader_eye_backend`.

Cloud Core expects two secret-manager maps:
- `TRADER_EYE_AGENT_DATABASE_URLS_JSON` (or `TRADER_EYE_AGENT_DATABASE_URLS_JSON_FILE`): one TLS PostgreSQL URL per Agent ID.
- `TRADER_EYE_AGENT_KEYS_JSON` (or `TRADER_EYE_AGENT_KEYS_JSON_FILE`): one account-bound HMAC credential per identical Agent ID.

The maps must have exactly matching Agent IDs. Each database principal must be mapped in `trader_eye.agent_principals` to the exact broker/server/login/currency. Do not store secrets in Git, the Windows client, or chat. No Agent principal has yet been provisioned and no authenticated runtime write/read test has passed.

The API is an ingestion-only service. It has no broker order-send/modify/close route. Deploy behind TLS ingress with network restrictions, request-size limits, rate limiting, and redacted logs. A successful container build is not deployment evidence; readiness and authenticated DEMO snapshot/replay tests are required.

## Development checks

```bash
python -m pip install -e ".[dev,policy]"
ruff format --check .
ruff check .
mypy packages/domain/src packages/contracts/src packages/risk-engine/src packages/persistence/src packages/position-management/src packages/reconciliation/src apps/windows-agent/src apps/cloud-core/src
pytest
python -m build
```

## Market history and analysis

The Windows Agent can collect closed MT5 OHLC bars, persist them locally, and produce deterministic replay, confirmed price-action structure, technical indicators, and optional market-regime reports. The analysis set includes Fibonacci, SMC/Liquidity, TPO, Elliott/Wyckoff, multi-timeframe confluence, scheduled-event risk, and a fail-closed scalping cost gate. FX tick volume is broker-specific and is not centralized traded volume; true Order Flow/Footprint/Delta remain unavailable without qualified Bid/Ask volume.

A deterministic OHLC backtester, fold-local walk-forward runner, IID trade bootstrap, and immutable experiment registry are available, but they have not yet been qualified against real broker history or a production strategy. The provider-neutral AI gateway exists, but external model orchestration and calibrated outputs are not production-qualified. None of these analytics authorizes orders.

## Evidence

The current main commit is `933bd61e05f65ecba8d149c938bb1dfea52b2f87`. CI, Security, and Package Check all succeeded on this exact commit (workflow run 286); CI reports 292 passing tests and the empty-PostgreSQL migration rebuild plus database-principal isolation job succeeded. This does not prove deployed Cloud Core, authenticated production Agent traffic, live Windows/MT5 operation, broker qualification, Demo performance, or live-trading readiness.
