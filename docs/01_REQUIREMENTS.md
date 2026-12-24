# Requirements and acceptance boundaries

## Phase 0
- Repository inventory, documented architecture, workflows and decision log.
- Reproducible Python developer setup.
- CI for lint, formatting, type checking and tests.
- Secret/runtime artifacts excluded from Git.

## Phase 1 — Windows Agent + MT5 read-only
- Host lifecycle and health checks.
- Read account, symbols/specifications, quotes, orders and positions.
- Durable event journal and local policy cache.
- No order submission.

## P0 safety requirements
1. Stale, invalid or conflicting critical data blocks new entries.
2. Cloud loss blocks new entries; local position management is permitted only with healthy MT5/broker connectivity and a valid, unexpired policy.
3. MT5/broker disconnect means the application cannot claim it is managing positions.
4. Unknown execution outcome blocks retries until reconciliation.
5. Risk Authority is deterministic and independent of model gateway.
6. Secrets never enter source control or logs.

A feature is complete only when its acceptance evidence exists. A file or diagram alone is not evidence.
