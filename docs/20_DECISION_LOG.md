# Decision Log

| ID | Decision | Status | Rationale |
|---|---|---|---|
| DEC-001 | Hybrid Cloud Core + Windows Agent + Operator Console | Accepted | Separates intelligence, local broker continuity and operator control. |
| DEC-002 | MT5/broker is execution source of truth | Accepted | Internal state must reconcile against broker state. |
| DEC-003 | main-only repository workflow | Accepted | Explicit project constraint; use small auditable commits and CI gates. |
| DEC-004 | READ_ONLY default; order submission disabled | Accepted | Foundation safety boundary. |
| DEC-005 | Native/API MT5 adapter preferred; UI automation supplementary | Accepted as direction | Exact bridge choice awaits compatibility spike. |
| DEC-006 | Workflow design documented in Mermaid | Implemented | Startup, market decision, outage, recovery and CI flows are explicit. |

## Open decisions
MT5 bridge choice; Windows service packaging; durable journal technology; cloud hosting and database; news/calendar providers and licensing; initial symbols/timeframes; numerical demo risk limits; policy signing protocol; model providers and cost budget.
