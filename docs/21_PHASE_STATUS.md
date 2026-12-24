# Phase Status and Evidence

| User-approved order | Workstream | Status | Closure evidence still required |
|---:|---|---|---|
| 1 | Account Risk Ledger | IN_PROGRESS — deterministic calculator hardened; durable UTC risk-day/high-water-mark store added with 9 tests; broker-deal persistence adapter added | Durable day-open/high-water-mark lifecycle, broker tick-value/currency qualification, portfolio correlation/concentration, cost buffers and final Risk Authority binding |
| 2 | Cloud Core ↔ Supabase | IN_PROGRESS — private PostgreSQL adapter, restricted role, backend-only RLS, HMAC ingress, atomic replay sequence and Windows Agent HTTPS sender implemented | Provision runtime LOGIN/HMAC secrets; deploy Cloud Core; run authenticated database and actual Windows/MT5 end-to-end smoke tests |
| 3 | Broker Reconciliation | IN_PROGRESS — account-scoped broker order/deal/position-to-intent engine, local intent enumeration, durable journal reporting and MT5 position-identifier correlation added | Independently verify full broker history coverage; correlate unknown submissions using a broker-side intent tag; persist/synchronize intents/events; run actual-account reconciliation drills |
| 4 | Windows Agent continuity and recovery | IN_PROGRESS — local journal, policy cache, read-only snapshot capture, history observations and durable outbound sequence counter exist | Convert one-shot runtime to supervised service; watchdog, reconnect/backoff, sleep-resume/crash drills, Windows Credential Manager integration and actual MT5 qualification |
| 5 | Risk Authority gates | IN_PROGRESS — policy validation and deterministic trade assessment exist | Bind account ledger and broker reconciliation to final gate; verify signed policy freshness, margin/correlation/concentration and kill-switch behavior |
| 6 | Demo Execution | NOT STARTED — order submission intentionally absent | Must pass workstreams 1–5 P0 gates; explicit demo-only enablement and owner approval required |
| 7 | Market Intelligence and analysis schools | NOT STARTED | Data-quality/replay/regime engine, school-specific evidence, no-lookahead and source-capability checks |
| 8 | Multi-AI Orchestration | NOT STARTED | Typed agent protocol, model gateway, timeout/fallback/cost governor, prompt-injection defenses and abstention tests |
| 9 | Strategy Lab and controlled learning | NOT STARTED | Backtest, OOS, walk-forward, cost/slippage models, experiment registry, promotion and rollback evidence |
| 10 | Personal Assistant, voice and telephony | NOT STARTED | Authenticated command boundary, text/voice, call provider qualification for Egypt, privacy and user-controlled contact windows |
| 11 | Operator Console and production operations | NOT STARTED | Dashboard, alerts, audit, signed installer/update, rollback, backups, runbooks and operational acceptance |

## Verified repository and platform evidence

- Repository: `mekamarket7-dev/Trader-Eye`; default branch: `main`.
- Current verified commit: `1575f5ef07bd57777610eb93ae9dafffeecf302a`.
- GitHub CI, Package Check and Security all passed on that commit. CI reports Ruff passed, mypy found no issues in 33 source files, 97 tests passed, and source/wheel distributions built successfully. Security includes dependency audit and Gitleaks secret scan.
- Supabase project `sbgrzhvgahyxrsbthrid` is ACTIVE_HEALTHY. Eight migrations are deployed and 15 tables exist in private schema `trader_eye`; all 15 have RLS enabled.
- `anon` and `authenticated` have no schema usage. The private schema is not exposed through PostgREST.
- The `trader_eye_backend` group is NOLOGIN, non-superuser, cannot create databases/roles, and cannot bypass RLS. It has no DELETE or execution-intent access. Backend-only RLS policies and column-level grants are limited to ingestion tables.
- Supabase Security/Performance/Health Advisor returned no warning-level issues after the latest migration.
- Existing implementation includes canonical domain snapshots; read-only MT5 account/symbol/quote/order/position/history adapter; SQLite WAL journal with SHA-256 hash chain; account-scoped local broker history store; position observation/reconciliation primitives; durable execution intent state machine and restart recovery; signed/expiring policy validation; deterministic trade assessment; and account risk-ledger calculation foundation.

## Account Risk Ledger increment

- The deterministic calculator computes cash-flow-adjusted daily PnL, daily loss, drawdown, current margin utilization, aggregate open-position stop risk, remaining daily risk capacity and dynamic new-trade cash budget. A separate SQLite WAL risk-day state store now persists opening anchors and cash-flow-adjusted high-water marks, invalidating continuity after missed sampling windows.
- Open-position stop risk is measured from current executable liquidation quote (Bid for BUY, Ask for SELL), not the entry price.
- Freshness gates cover account, position snapshot, symbol specification and quote. Missing/stale evidence, missing quotes, duplicate position/deal IDs, unprotected/breached stops, incomplete history, wrong currency, unknown non-zero deal components, max position count, margin limit, policy mismatch and kill switch fail closed.
- `tests/unit/test_risk_ledger.py` contains 18 focused tests for calculation and fail-closed behavior.
- Durable day-open equity/high-water-mark lifecycle, broker-specific tick-value currency qualification, cross-asset correlation/concentration, transaction-cost/gap buffers and final Risk Authority binding remain open.

## Supabase and Cloud Core integration increment

- Added `PostgresBrokerSnapshotRepository` for direct TLS PostgreSQL access to the private schema. It persists account snapshots, symbol specifications, market quotes, positions (including separate MT5 position identifier), active/historical orders, append-only order observations, immutable deals, idempotent risk-ledger entries and agent heartbeats in one transaction.
- The repository uses parameterized SQL, account identity checks, snapshot fingerprints, stale-snapshot rejection, immutable deal conflict detection, account-scoped risk idempotency keys and fail-closed incomplete-position handling.
- Added a restricted non-login `trader_eye_backend` group, column-level grants and RLS policies targeted only to that group. It has no DELETE, DDL, execution-intent or broker-order-submission privileges.
- Added an internal FastAPI ingestion endpoint with per-agent HMAC-SHA256 authentication, a 30-second timestamp window, a 2 MB request limit and an atomic monotonically increasing request sequence in `agent_heartbeats`. Replay/out-of-order sequence rejects and rolls back the full snapshot transaction.
- Added a Windows Agent HTTPS sender using the same HMAC wire contract, exact-body signing, a durable SQLite WAL sequence counter, HTTPS-only transport and redirect rejection. It preserves the local journal if Cloud Core cannot be reached.
- Windows Agent capture adds every open-position and pending-order symbol to the symbol-spec/quote set and collects the current UTC-day history window. History is deliberately flagged incomplete until broker coverage is independently qualified; the Risk Ledger therefore remains in `SAFE_HOLD`.
- Added optional PostgreSQL and Cloud Core dependencies, with no credentials in source. `TRADER_EYE_DATABASE_URL`, `TRADER_EYE_AGENT_KEYS_JSON` and the Windows agent HMAC key are runtime secrets only.
- Supabase migration `20261224123846_add_mt5_position_identifier.sql` adds a nullable, constrained and indexed `position_identifier` column to `broker_positions`. It is deployed and RLS remains enabled.
- Added tests for HMAC signing/verification, durable sequence persistence, request replay, snapshot decoding, transactional persistence, MT5 position identifiers and fail-closed evidence.
- The endpoint and Windows sender are ingestion-only and hardcode `READ_ONLY`; no broker order-send/modify/close route exists.

## Broker Reconciliation increment

- Added deterministic `reconcile_broker_state` to compare local execution intents with active orders, historical orders, broker deals and current positions.
- Added `ExecutionStateStore.list_all()` to load the durable account-local intent set in deterministic order.
- The Windows Agent runs reconciliation on each read-only snapshot and stores the report in the hash-chained local journal as `BROKER_RECONCILIATION`.
- Matching uses broker order ticket to local `broker_order_id`, then MT5 deal `position_id` to the distinct `PositionSnapshot.position_identifier`; it never assumes a position ticket equals a position identifier.
- Unmatched broker activity, duplicate tickets, unknown deal types, contradictory rejected intents, unresolved submissions, missing position identifiers and incomplete evidence fail closed. Evidence found for an unresolved intent is reported but never automatically advances the state machine.
- The engine is read-only and does not send/modify/cancel/close orders.

## Remaining blockers and qualification

- The restricted PostgreSQL LOGIN role and HMAC keys have not yet been provisioned in Cloud Core/Windows runtime secrets. Therefore a real authenticated Supabase write/read smoke test has not been performed.
- The Cloud Core API has not yet been deployed behind managed TLS ingress, network restrictions, rate limiting and operational monitoring.
- The Windows Agent sender has not yet been exercised on the owner's actual Windows terminal and broker account. Windows Credential Manager integration remains open; current environment variables are placeholders for protected secret provisioning.
- Broker history is deliberately marked incomplete until the MT5 terminal/account history range is independently verified. The current UTC-day request does not cover the full lifetime of all open positions; no reconciliation or risk authorization can proceed while this flag is false.
- Local execution intents are not yet mirrored to Supabase; no broker-side client intent tag is implemented to recover a lost submission response when the order ticket is unknown.
- Broker-specific ticket semantics, deal-type mappings, account mode (netting/hedging), and history completeness must be qualified against the actual MT5 account.
- No broker order submission/modify/close implementation exists. Demo and live trading remain disabled.
- Linux CI does not certify Windows service behavior, MT5 connectivity, terminal restarts, or broker-side execution.
