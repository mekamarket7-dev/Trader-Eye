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
python -m pip install -e ".[mt5,policy,windows-secrets]"
$env:TRADER_EYE_MODE = "READ_ONLY"
$env:TRADER_EYE_SYMBOLS = "EURUSD,GBPUSD"
$env:TRADER_EYE_JOURNAL = ".\runtime\agent-journal.sqlite3"
$env:TRADER_EYE_EXECUTION_STATE_DB = ".\runtime\execution-state.sqlite3"
# Optional Cloud Core sync. Store the key interactively in Windows Credential Manager once:
# python -m trader_eye_agent.secret_store set cloud-agent-hmac
# Development-only override (avoid for normal operation):
# $env:TRADER_EYE_AGENT_HMAC_KEY_B64 = "<provisioned-base64-key>"
$env:TRADER_EYE_CLOUD_URL = "https://your-cloud-host"
$env:TRADER_EYE_AGENT_ID = "owner-windows-01"
$env:TRADER_EYE_SEQUENCE_DB = ".\runtime\agent-sequence.sqlite3"
# Optional signed risk policy. If absent, account_risk_state remains SAFE_HOLD.
# Ed25519 public verification key only; the private signing key stays with the trusted issuer.
# $env:TRADER_EYE_POLICY_VERIFY_KEY_B64 = "<base64-public-key>"
# Trusted issuer only: set TRADER_EYE_POLICY_PRIVATE_KEY_B64 in its secret manager
# python scripts/sign_risk_policy.py policy.json signed-policy-envelope.json
# Windows Agent: python -m trader_eye_agent.policy_install .\secure\risk-policy-envelope.json
# $env:TRADER_EYE_POLICY_CACHE = ".\runtime\risk-policy.json"
$env:TRADER_EYE_AGENT_INTERVAL_SECONDS = "15"
$env:TRADER_EYE_HISTORY_REFRESH_SECONDS = "60"
# Only after manually verifying the terminal's full "All History" range:
# $env:TRADER_EYE_HISTORY_START_UTC = "2020-01-01T00:00:00Z"
# $env:TRADER_EYE_HISTORY_COVERAGE_CONFIRMED = "true"
python -m trader_eye_agent.main
```

The Agent reads its Cloud ingress HMAC key from Windows Credential Manager when Cloud Core sync is configured and no development-only environment override is present. The key is stored for the current Windows user and is never passed as a command-line argument. The Agent loads a locally signed, account-bound risk policy when configured and calculates an account-level risk state from the verified broker evidence. If no valid policy or day anchor exists, it explicitly remains SAFE_HOLD. The Agent runs as a supervised foreground process, captures read-only snapshots every 15 seconds by default, and retries failures with bounded exponential backoff. Press Ctrl+C to stop it cleanly. It refreshes broker history every 60 seconds by default; current account/position/order/quote snapshots are refreshed each cycle. Full-history attestation is opt-in and must only be enabled after verifying "All History" and the earliest available account record in MT5. A first run outside the UTC risk-day boundary remains SAFE_HOLD for risk authorization. A Task Scheduler installer/remover for the interactive MT5 user session is provided in scripts/; see docs/27_WINDOWS_AGENT_DEPLOYMENT.md. The scripts have not been executed on the owner's Windows machine yet. The terminal must already be installed and connected. The adapter never logs in with credentials; it attaches to the locally running terminal session. Do not put broker passwords in environment files.

## Trusted Cloud Core → Supabase persistence

The `trader_eye` schema remains private and is not exposed through PostgREST. The Cloud Core code now expects a dedicated PostgreSQL LOGIN principal per Agent, not a shared runtime login or service-role API key. Migration 14 that enforces this identity boundary is staged on `main` but has not yet been applied to production; keep Cloud Core runtime disabled until the migration and per-Agent roles are provisioned. See `docs/23_SUPABASE_BACKEND_INTEGRATION.md`, `docs/24_SUPABASE_RUNTIME_ROLE.md`, `docs/40_DATABASE_TENANT_ISOLATION.md`, and `docs/28_POLICY_SIGNATURES.md` for role provisioning and runtime setup.

Install the optional dependencies with `python -m pip install -e ".[postgres,cloud,policy]"`. Configure `TRADER_EYE_AGENT_DATABASE_URLS_JSON` and `TRADER_EYE_AGENT_KEYS_JSON` only in the Cloud Core secret manager. Both maps must contain exactly the same Agent IDs; each database URL must use that Agent's dedicated PostgreSQL principal. Each agent credential is bound to one exact broker login, server and deposit currency. Do not put credentials in the Windows client, repository, `.env.example`, or chat.

Run the internal API behind TLS ingress:

```bash
uvicorn --factory trader_eye_cloud_core.http_api:create_app_from_environment --host 127.0.0.1 --port 8080
```

The API verifies HMAC-SHA256 signatures, a 30-second timestamp window and a persistent increasing request sequence. `GET /internal/health/live` reports process liveness; `GET /internal/health/ready` checks every dedicated Agent database connection, the non-spoofable `session_user` mapping, disabled `SET ROLE`, restricted privileges, and RLS posture. The Windows Agent has an HTTPS-only sender with a durable SQLite sequence counter. The API ingests broker observations only; it has no broker order-send/modify/close route. A production-oriented container build is provided in Dockerfile.cloud-core; deployment, secret injection and TLS/network requirements are documented in docs/29_CLOUD_CORE_CONTAINER.md.

A hardened Docker Compose template is available at `deploy/docker-compose.cloud-core.yml` and supports mounted secret files via `TRADER_EYE_AGENT_DATABASE_URLS_JSON_FILE` and `TRADER_EYE_AGENT_KEYS_JSON_FILE`. A real authenticated database write/read smoke test remains pending until the operator applies the account-isolation migration, provisions one restricted LOGIN principal and mapping per Agent, and deploys Cloud Core with per-Agent URLs and HMAC keys. Supabase MCP administration access is not a substitute for that runtime test. See `docs/25_CLOUD_CORE_INGESTION.md` and `docs/26_BROKER_RECONCILIATION.md`.

## Development checks

```bash
python -m pip install -e ".[dev,policy]"
ruff format .
ruff check .
mypy packages/domain/src packages/contracts/src packages/risk-engine/src packages/persistence/src packages/position-management/src packages/reconciliation/src apps/windows-agent/src apps/cloud-core/src
pytest
python -m build
```

## Market history and analysis

The Windows Agent can collect closed MT5 OHLC bars for M5/M15/H1 by default, persist them locally, and produce deterministic replay, confirmed price-action structure, technical indicators and optional per-series market-regime reports. The analysis set now includes Fibonacci, SMC/Liquidity, TPO, Elliott/Wyckoff, multi-timeframe confluence, scheduled-event risk and a fail-closed scalping cost gate. FX tick volume is broker-specific and is not centralized traded volume; true Volume Profile/Order Flow remain unavailable without qualified per-price and Bid/Ask volume.

Cloud OHLC batch-sync code and account-scoped migration `20261224224601_scope_market_bars_to_broker_account` are in the repository and the first 13 migrations are recorded as applied in Supabase. Migration 14 (`20261225010000_enforce_database_principal_account_isolation`) is staged on `main` and not yet applied to production. Cloud Core has not been deployed/authenticated. Important: current backend RLS policies still include broad `USING (true)` predicates; account-level database isolation is a P1 remediation and must be completed before any multi-account runtime is enabled. The provider-neutral AI gateway is implemented but no external model provider or API key is configured. A deterministic OHLC backtester, fold-local walk-forward runner, IID trade bootstrap and immutable experiment registry are available; they have not yet been qualified against real broker history or a production strategy. None of these analytics authorizes orders.

See docs/30_MARKET_DATA_QUALITY.md, docs/31_OHLC_MARKET_HISTORY_REPLAY.md, docs/32_FIBONACCI_SMC_TPO_ANALYSIS.md, docs/34_ELLIOTT_WYCKOFF_CANDIDATE_ENGINES.md, docs/35_MULTI_TIMEFRAME_EVENT_AND_COST_GATES.md, docs/36_ANALYSIS_ROUTING_AND_SCENARIO_SYNTHESIS.md, docs/37_PROVIDER_NEUTRAL_MODEL_GATEWAY.md, docs/38_BACKTEST_AND_WALK_FORWARD.md, docs/39_STRATEGY_LAB_EXPERIMENTS.md and docs/21_PHASE_STATUS.md.

## Design and evidence

The diagrams in `docs/18_WORKFLOW_DESIGN.md` describe intended workflows. Implementation status is recorded separately and requires test or operational evidence. No source file or diagram alone proves readiness.
