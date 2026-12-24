# Phase Status and Evidence

| User-approved order | Workstream | Status | Closure evidence still required |
|---:|---|---|---|
| 1 | Account Risk Ledger | IMPLEMENTED — deterministic calculation foundation; initial CI passed | Additional freshness, broker-enum, currency conversion, margin and portfolio exposure qualification; persistent baseline lifecycle and broker evidence validation |
| 2 | Cloud Core ↔ Supabase | IN_PROGRESS — private PostgreSQL adapter and restricted DB role migration added | Provision restricted login; configure runtime secret; run authenticated Supabase write/read integration test; connect Cloud Core ingestion endpoint |
| 3 | Broker Reconciliation | IN_PROGRESS — position and execution-state primitives exist | Reconcile every order/deal/position to intents; detect manual/unknown broker activity; prove complete history windows and no-duplicate recovery |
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
- Current recorded commit before the Supabase adapter increment: `034cfc12792508b05cda2393cc42f8545904948f`.
- GitHub CI, Package Check and Security workflows all completed successfully on that commit. The CI workflow covers Ruff, mypy, unit/integration tests and package build; Security includes dependency audit and secret scanning.
- Supabase project `sbgrzhvgahyxrsbthrid` is ACTIVE_HEALTHY. Three original migrations plus two backend-role migrations are deployed and 15 tables exist in private schema `trader_eye`; all 15 have RLS enabled and no data rows were present during the latest table inventory.
- `anon` and `authenticated` have no schema/table access. The `trader_eye` schema is not exposed through PostgREST. The service-role API key is not embedded in the Windows Agent or repository.
- Existing implementation includes canonical domain snapshots; read-only MT5 account/symbol/quote/order/position/history adapter; SQLite WAL journal with SHA-256 hash chain; account-scoped local broker history store; position observation/reconciliation primitives; durable execution intent state machine and restart recovery; signed/expiring policy validation; deterministic trade assessment; and account risk-ledger calculation foundation.

## Account Risk Ledger increment

- `packages/risk-engine/src/trader_eye_risk/ledger.py` computes cash-flow-adjusted daily PnL, daily loss, drawdown, open-position stop risk, remaining daily risk capacity and a dynamic cash risk budget based on current equity.
- Missing/incomplete history or position evidence, unprotected positions, duplicate deal keys, unknown non-zero deal components, currency mismatch, invalid policy and account mismatch fail closed to `SAFE_HOLD`.
- `tests/unit/test_risk_ledger.py` covers the principal calculation and fail-closed paths.
- CI/Package Check/Security all passed on commit `034cfc12792508b05cda2393cc42f8545904948f`.

## Supabase integration increment

- Added `PostgresBrokerSnapshotRepository` in `packages/persistence/src/trader_eye_persistence/postgres_repository.py` for direct TLS PostgreSQL access to the private schema; the Data API schema is not exposed.
- The repository uses parameterized SQL, transactional batches, account identity checks, timestamp/fingerprint checks, immutable deal conflict detection, account-scoped risk-ledger idempotency keys and heartbeat upserts.
- Added optional `psycopg` dependency under `[postgres]`; it is lazily imported and not required by core domain packages.
- Added `.env.example` placeholder `TRADER_EYE_DATABASE_URL` with no credential value.
- Added `docs/23_SUPABASE_BACKEND_INTEGRATION.md` and `docs/24_SUPABASE_RUNTIME_ROLE.md`.
- Added migrations `20261224120556_create_trader_eye_backend_role.sql` and `20261224120616_tighten_trader_eye_backend_column_grants.sql`.
- Supabase verified the non-login role is not superuser, cannot create databases/roles, and cannot log in. Column grants were verified; the role receives no DELETE, DDL or execution-intent privileges.
- Added fake-DB unit tests for TLS URL validation, parameterized writes, transaction rollback, duplicate evidence validation and deal classification.
- This adapter is persistence-only; it does not submit or control broker orders.

## Remaining blockers and qualification

- The restricted PostgreSQL LOGIN role and its secret have not yet been provisioned in the Cloud Core runtime. Therefore a real authenticated Supabase write/read smoke test has not been performed.
- The MT5 adapter has not yet been exercised against the owner's actual Windows terminal and broker account. The deal-type mapping and account history completeness must be qualified against that broker.
- Supabase broker history, positions and risk ledger are not yet reconciled end-to-end against execution intents and current MT5 state.
- Day-open equity and cash-flow-adjusted high-water-mark lifecycle persistence, tick-value conversion, commission/slippage/gap buffers, margin, correlation and concentration controls remain open.
- No broker order submission/modify/close implementation exists. Demo and live trading remain disabled.
- Linux CI does not certify Windows service behavior, MT5 connectivity, terminal restarts, or broker-side execution.
