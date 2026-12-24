# Decision Log

| ID | Decision | Status | Rationale |
|---|---|---|---|
| DEC-001 | Hybrid Cloud Core + Windows Agent + Operator Console | Accepted | Separates intelligence, local broker continuity and operator control. |
| DEC-002 | MT5/broker is execution source of truth | Accepted | Internal state must reconcile against broker state. |
| DEC-003 | main-only repository workflow | Accepted | Explicit project constraint; use small auditable commits and CI gates. |
| DEC-004 | READ_ONLY default; order submission disabled | Accepted | Foundation safety boundary. |
| DEC-005 | Native/API MT5 adapter preferred; UI automation supplementary | Accepted as direction | Exact bridge choice awaits compatibility spike. |
| DEC-006 | Workflow design documented in Mermaid | Implemented | Startup, market decision, outage, recovery and CI flows are explicit. |
| DEC-007 | Cloud Core uses direct TLS PostgreSQL access to private `trader_eye` schema | Accepted | Avoids exposing the private schema through PostgREST or placing a service-role key in desktop/client components. |
| DEC-008 | Cloud Core runtime uses dedicated LOGIN role inheriting `trader_eye_backend` | Migration added; operator provisioning pending | Least privilege: no DELETE, DDL, role management or execution submission permissions. |
| DEC-009 | Supabase sync is transactional and immutable for broker deals | Implemented in repository adapter; real DB smoke test pending | Partial writes or conflicting deal-ticket reuse must not silently corrupt risk evidence. |

## Open decisions

- Exact MT5 bridge compatibility and Windows service packaging.
- Supabase runtime LOGIN role provisioning and connection endpoint (direct vs session pooler) based on deployment network.
- Broker-specific MT5 deal type and account-currency tick-value qualification.
- Risk-day boundary and durable day-open/high-water-mark lifecycle.
- Initial symbols/timeframes and numerical demo risk limits.
- News/calendar providers and licensing.
- Model providers and cost budget.
- Telephony provider supporting Egypt and user-selected call windows.
