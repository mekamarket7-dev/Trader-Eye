# Phase Status and Evidence

| User-approved order | Workstream | Status | Closure evidence still required |
|---:|---|---|---|
| 1 | Account Risk Ledger | IN_PROGRESS — deterministic calculator hardened; 18 focused tests; broker-deal persistence adapter added | Durable day-open/high-water-mark lifecycle, broker tick-value/currency qualification, portfolio correlation/concentration, cost buffers and final Risk Authority binding |
| 2 | Cloud Core ↔ Supabase | IN_PROGRESS — private PostgreSQL adapter, restricted role, column grants and backend-only RLS policies deployed | Provision LOGIN role; configure runtime secret; perform authenticated write/read smoke test; build Cloud Core ingestion API and connect Windows Agent |
| 3 | Broker Reconciliation | IN_PROGRESS — local history, position observation and execution-state primitives exist | Reconcile every order/deal/position to intents; detect manual/unknown broker activity; prove complete history windows and no-duplicate recovery |
| 4 | Windows Agent continuity and recovery | IN_PROGRESS — local journal, policy cache and read-only runtime foundations exist | Windows service lifecycle, watchdog, disconnect state machine, restart/sleep-resume/crash drills and actual MT5 terminal qualification |
| 5 | Risk Authority gates | IN_PROGRESS — policy validation and deterministic trade assessment exist | Bind account ledger and portfolio exposure to final gate; verify signed policy freshness, margin/correlation/concentration and kill-switch behavior |
| 6 | Demo Execution | NOT STARTED — order submission intentionally absent | Must pass workstreams 1–5 P0 gates; explicit demo-only enablement and owner approval required |
| 7 | Market Intelligence and analysis schools | NOT STARTED | Data-quality/replay/regime engine, school-specific evidence, no-lookahead and source-capability checks |
| 8 | Multi-AI Orchestration | NOT STARTED | Typed agent protocol, model gateway, timeout/fallback/cost governor, prompt-injection defenses and abstention tests |
| 9 | Strategy Lab and controlled learning | NOT STARTED | Backtest, OOS, walk-forward, cost/slippage models, experiment registry, promotion and rollback evidence |
| 10 | Personal Assistant, voice and telephony | NOT STARTED | Authenticated command boundary, text/voice, call provider qualification for Egypt, privacy and user-controlled contact windows |
| 11 | Operator Console and production operations | NOT STARTED | Dashboard, alerts, audit, signed installer/update, rollback, backups, runbooks and operational acceptance |

## Verified repository and platform evidence

- Repository: `mekamarket7-dev/Trader-Eye`; default branch: `main`.
- Current verified commit: `394a6ef682388395344a4a5ec73b63a125b8f52f`.
- GitHub CI, Package Check and Security all passed on that commit. CI reports Ruff passed, mypy found no issues in 28 source files, 69 tests passed, and distributions built successfully. Security includes dependency audit and Gitleaks secret scan.
- Supabase project `sbgrzhvgahyxrsbthrid` is ACTIVE_HEALTHY. Six migrations are deployed and 15 tables exist in private schema `trader_eye`; all 15 have RLS enabled.
- `anon` and `authenticated` have no schema usage. The private schema is not exposed through PostgREST.
- The `trader_eye_backend` group is NOLOGIN, non-superuser, cannot create databases/roles, and cannot bypass RLS. It has no DELETE or execution-intent access. Backend-only RLS policies and column-level grants are limited to nine ingestion tables.
- Supabase Security/Performance/Health Advisor returned no warning-level issues after the latest migration.
- Existing implementation includes canonical domain snapshots; read-only MT5 account/symbol/quote/order/position/history adapter; SQLite WAL journal with SHA-256 hash chain; account-scoped local broker history store; position observation/reconciliation primitives; durable execution intent state machine and restart recovery; signed/expiring policy validation; deterministic trade assessment; and account risk-ledger calculation foundation.

## Account Risk Ledger increment

- The deterministic calculator computes cash-flow-adjusted daily PnL, daily loss, drawdown, current margin utilization, aggregate open-position stop risk, remaining daily risk capacity and dynamic new-trade cash budget.
- Open-position stop risk is measured from current executable liquidation quote (Bid for BUY, Ask for SELL), not the entry price.
- Freshness gates cover account, position snapshot, symbol specification and quote. Missing/stale evidence, missing quotes, duplicate position/deal IDs, unprotected/breached stops, incomplete history, wrong currency, unknown non-zero deal components, max position count, margin limit, policy mismatch and kill switch fail closed.
- `tests/unit/test_risk_ledger.py` contains 18 focused tests for calculation and fail-closed behavior.
- Durable day-open equity/high-water-mark lifecycle, broker-specific tick-value currency qualification, cross-asset correlation/concentration, transaction-cost/gap buffers and final Risk Authority binding remain open.

## Supabase integration increment

- Added `PostgresBrokerSnapshotRepository` in `packages/persistence/src/trader_eye_persistence/postgres_repository.py` for direct TLS PostgreSQL access to the private schema; the Data API schema is not exposed.
- The repository uses parameterized SQL, transactional batches, account identity checks, timestamp/fingerprint checks, immutable deal conflict detection, account-scoped risk-ledger idempotency keys and heartbeat upserts.
- It refuses to persist a position snapshot unless the caller explicitly marks it complete. Incomplete history remains flagged and cannot authorize risk.
- Added optional `psycopg` dependency under `[postgres]`; it is lazily imported and not required by core domain packages.
- Added `.env.example` placeholder `TRADER_EYE_DATABASE_URL` with no credential value.
- Added docs `23_SUPABASE_BACKEND_INTEGRATION.md` and `24_SUPABASE_RUNTIME_ROLE.md`.
- Added migrations `20261224120556_create_trader_eye_backend_role.sql`, `20261224120616_tighten_trader_eye_backend_column_grants.sql`, and `20261224121354_allow_backend_ingest_rls_policies.sql`.
- Supabase verified the restricted group is NOLOGIN and does not have superuser, create database/role or RLS-bypass attributes. It has explicit policies only on the ingestion tables and no DELETE or execution-intent access.
- Added 7 fake-DB unit tests for TLS URL validation, parameterized writes, transaction rollback, incomplete-position rejection and idempotency/deal classification.
- This adapter is persistence-only; it does not submit or control broker orders.

## Remaining blockers and qualification

- The restricted PostgreSQL LOGIN role and its secret have not yet been provisioned in the Cloud Core runtime. Therefore a real authenticated Supabase write/read smoke test has not been performed.
- The Cloud Core ingestion HTTP/service boundary and authenticated Windows Agent → Cloud Core transport are not yet implemented.
- The MT5 adapter has not yet been exercised against the owner's actual Windows terminal and broker account. The deal-type mapping and account history completeness must be qualified against that broker.
- Supabase broker history, positions and risk ledger are not yet reconciled end-to-end against execution intents and current MT5 state.
- No broker order submission/modify/close implementation exists. Demo and live trading remain disabled.
- Linux CI does not certify Windows service behavior, MT5 connectivity, terminal restarts, or broker-side execution.
