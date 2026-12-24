# Phase Status and Evidence

| Phase | Scope | Status | Evidence required to close |
|---|---|---|---|
| 0 | Repository foundation and CI | IN_PROGRESS | Green CI, clean wheel build, dependency/secret scan and documented inventory |
| 1 | Windows Agent + MT5 read-only | IN_PROGRESS | Windows demo terminal verification for account/specs/quotes/orders/positions and restart tests |
| 2 | Continuity, local position observation and reconciliation | IN_PROGRESS | P0 disconnect/restart drills, complete order/deal reconciliation and operator recovery |
| 3 | Deterministic Risk Authority + demo execution | NOT_STARTED | Risk boundary and no-duplicate demo execution tests |
| 4 | Market data quality, sessions, context and regime | NOT_STARTED | Deterministic replay and stale/gap tests |
| 5 | Analysis schools | NOT_STARTED | Per-school reproducibility, no-lookahead and conflict tests |
| 6 | News/macro | NOT_STARTED | Source, revision, UTC/DST and event shield tests |
| 7 | Multi-AI orchestration | NOT_STARTED | Timeout/schema/fallback/budget and abstention tests |
| 8 | Strategy Lab | NOT_STARTED | OOS, walk-forward, cost and promotion evidence |
| 9 | Console, packaging and release | NOT_STARTED | Security review, recovery drills and explicit owner approval |

## Current implementation evidence
- Canonical account, symbol, quote, order and position snapshots with validation: implemented.
- Versioned event envelope and deterministic JSON representation: implemented.
- SQLite WAL event journal with SHA-256 hash chain and tamper-detection test: implemented.
- Bounded journal event read and latest-event APIs: implemented.
- Read-only MT5 adapter methods: implemented; actual terminal verification requires Windows + installed MT5 demo terminal.
- Agent read-only snapshot orchestration and fake-broker integration test: implemented.
- Deterministic position observer and durable successive-snapshot comparison: implemented with fake-broker integration coverage.
- Broker order submission/modify/close: intentionally absent.
- Linux CI can validate package behavior but cannot certify Windows terminal behavior.
