# Phase Status and Evidence

| Phase | Scope | Status | Evidence required to close |
|---|---|---|---|
| 0 | Repository foundation and CI | COMPLETE | CI, type checks, tests, package build, dependency audit and secret scan passed on the current recorded release candidate |
| 1 | Windows Agent + MT5 read-only | IN_PROGRESS | Windows demo terminal verification for account/specs/quotes/orders/positions/history, symbol selection behavior and restart tests |
| 2 | Continuity, local position observation and reconciliation | IN_PROGRESS | Complete broker history coverage, execution-intent correlation, manual-change detection, P0 disconnect/restart drills and operator recovery |
| 3 | Deterministic Risk Authority + demo execution | IN_PROGRESS — account risk-ledger calculation foundation added; persistence, reconciliation and execution qualification remain incomplete | Account risk ledger ingestion, broker reconciliation, no-duplicate demo execution and fail-closed recovery tests; no broker submission adapter exists |
| 4 | Market data quality, sessions, context and regime | NOT_STARTED | Deterministic replay, source-quality, stale/gap and session-boundary tests |
| 5 | Analysis schools | NOT_STARTED | Per-school reproducibility, no-lookahead and conflict tests |
| 6 | News/macro | NOT_STARTED | Source, revision, UTC/DST and event-shield tests |
| 7 | Multi-AI orchestration | NOT_STARTED | Timeout/schema/fallback/budget and abstention tests |
| 8 | Strategy Lab | NOT_STARTED | OOS, walk-forward, cost and promotion evidence |
| 9 | Console, packaging and release | NOT_STARTED | Security review, recovery drills and explicit owner approval |

## Verified implementation evidence

- Canonical account, symbol, quote, order and position snapshots with validation.
- Versioned event envelope and deterministic JSON representation.
- SQLite WAL event journal with SHA-256 hash chain, bounded event reads, latest-event lookup and tamper-detection test.
- Read-only MT5 adapter methods for account, symbols, quotes, open orders and positions.
- Read-only MT5 historical order/deal retrieval with UTC range validation, deterministic sorting, explicit API-error handling and support for non-trade balance/cash-flow deals.
- Account-scoped SQLite broker-history store: idempotent ticket ingestion, immutable deal conflict detection, retained historical-order observations and transactional rollback.
- Broker history sync orchestration records requested-range coverage in the tamper-evident local journal. Empty history is explicitly not treated as proof that an order was rejected or never executed.
- Deterministic position observer and durable successive-snapshot comparison with fake-broker integration coverage.
- Durable execution intent registry with unique idempotency keys, canonical intent conflict detection, atomic guarded state transitions, persisted event history and restart recovery.
- Unknown submission outcomes cannot be blindly retried; broker evidence is required to resolve them.
- Supabase project sbgrzhvgahyxrsbthrid is ACTIVE_HEALTHY. Deployed versioned migrations create 15 tables in the non-exposed trader_eye schema for broker accounts, account snapshots, symbol specs, market quotes/bars, positions, orders/order observations, deals, execution intents/events, risk ledger entries, agent heartbeats, analysis runs and system events.
- All 15 Supabase core tables have RLS enabled. Schema/table privileges are withheld from anon and authenticated; service_role has only the grants needed by the backend. The Supabase-managed RLS event trigger was tested after revoking direct function execution from API roles.
- Supabase security advisor returned no warning-level security findings after the privilege hardening migration. RLS-without-policy informational findings are intentional for this private backend-only schema: API roles cannot access it, and the backend service role bypasses RLS.
- CI, Ruff, mypy, unit/integration tests and distribution build passed on commit bf9313830c22fc259a1b574adb8ca47ebbe59782.
- Package Check passed on the same commit.
- Security workflow passed on the same commit, including dependency audit and Gitleaks secret scan.

## Current implementation increment

- Added a pure, deterministic account risk-ledger calculator in
  packages/risk-engine/src/trader_eye_risk/ledger.py.
- The calculator computes cash-flow-adjusted daily PnL, daily loss, drawdown,
  aggregate open-position stop risk, remaining daily risk capacity and a
  dynamic new-trade cash risk budget from current equity.
- Incomplete history/position evidence, unprotected positions, unknown deal
  components, duplicate deal IDs, currency mismatches and policy/account
  failures fail closed to SAFE_HOLD.
- Added unit tests covering dynamic equity sizing, deposits/withdrawals,
  daily-loss and drawdown limits, open-position risk reservation and
  fail-closed evidence handling.
- Added docs/22_ACCOUNT_RISK_LEDGER.md as the calculation contract.

## Outstanding qualification

- MT5 history API reads and local persistence are implemented, but the actual broker terminal history has not yet been exercised on the owner's Windows/MT5 installation. Terminal history availability and selected history range must be verified; a successful API response does not certify that the broker supplied the complete account history.
- Supabase schema is deployed and verified, but the Windows Agent/Cloud Core data synchronization client is not yet connected to it. No service-role key or database password is stored in the repository or shared chat. Backend secret provisioning and a real authenticated write/read integration test remain outstanding.
- Historical orders/deals are not yet fully reconciled against execution intents and the account risk ledger.
- The Supabase risk-ledger table exists; the deterministic calculation foundation is present, but operational ingestion and persistent high-water-mark/day-open baseline management remain to be implemented.
- No broker order submission/modify/close implementation is present. No demo order submission or live trading is enabled or authorized.
- CI runs on Linux and does not certify Windows/MT5 behavior. No Windows terminal verification or broker demo-forward qualification has been performed.
