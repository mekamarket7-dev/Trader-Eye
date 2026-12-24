# Phase Status and Evidence

| Phase | Scope | Status | Evidence required to close |
|---|---|---|---|
| 0 | Repository foundation and CI | IN_PROGRESS | CI green, clean wheel build, security scan and documented inventory |
| 1 | Windows Agent + MT5 read-only | IN_PROGRESS | Windows demo terminal verification for account/specs/quotes/orders/positions and restart tests |
| 2 | Continuity, local position observation and reconciliation | NOT_STARTED | P0 disconnect, journal recovery and reconciliation drills |
| 3 | Deterministic Risk Authority + demo execution | NOT_STARTED | Risk boundary and no-duplicate demo execution tests |
| 4 | Market data quality, sessions, context and regime | NOT_STARTED | Deterministic replay and stale/gap tests |
| 5 | Analysis schools | NOT_STARTED | Per-school reproducibility, no-lookahead and conflict tests |
| 6 | News/macro | NOT_STARTED | Source, revision, UTC/DST and event shield tests |
| 7 | Multi-AI orchestration | NOT_STARTED | Timeout/schema/fallback/budget and abstention tests |
| 8 | Strategy Lab | NOT_STARTED | OOS, walk-forward, cost and promotion evidence |
| 9 | Console, packaging and release | NOT_STARTED | Security review, recovery drills and explicit owner approval |

## Current implementation evidence
- Read-only domain snapshots and validation: implemented with unit tests.
- SQLite WAL event journal with SHA-256 hash chain and tamper test: implemented.
- MT5 adapter read methods: implemented; requires Windows + installed terminal for live adapter verification.
- Agent snapshot orchestration: implemented with fake-broker integration test.
- Broker order submission/modify/close: intentionally absent.
- CI: last observed run failed at Ruff import sorting; latest commit's CI must be rechecked.
