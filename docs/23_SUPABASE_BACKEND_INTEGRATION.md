# Supabase Private PostgreSQL Integration

## Architecture and trust boundary

Cloud Core writes to Supabase PostgreSQL using a dedicated database login that inherits the non-login `trader_eye_backend` privilege group. The `trader_eye` schema remains private and is not added to PostgREST's exposed schemas. This avoids broadening the Data API surface and avoids putting a service-role API key in a client or desktop agent. The Windows Agent authenticates to Cloud Core; only Cloud Core receives the database connection secret.

Each authenticated Agent uses a dedicated PostgreSQL LOGIN URL selected from `TRADER_EYE_AGENT_DATABASE_URLS_JSON` by its verified Agent ID. Connections use TLS, parameterized SQL, and a bounded connection timeout. The adapter lazily imports psycopg, so the core package and Linux CI do not require a PostgreSQL driver unless the `postgres` extra is installed.

## Installation and configuration

Install the backend extra:

```bash
python -m pip install -e ".[postgres]"
```

Provision one restricted PostgreSQL LOGIN principal per Agent using `docs/24_SUPABASE_RUNTIME_ROLE.md` and `docs/40_DATABASE_TENANT_ISOLATION.md`, then store each URL in the Cloud Core secret manager. Never commit it, put it in `.env.example`, or send it in chat. The code rejects plaintext SSL modes and adds `sslmode=require` when no SSL mode is supplied. Prefer `verify-full` with the Supabase root certificate when the deployment has it configured.

## Persisted evidence

`PostgresBrokerSnapshotRepository.sync_snapshot` writes one account snapshot transactionally, including broker identity, account snapshots, versioned symbol specifications, market quotes, open-position observations (including distinct MT5 `position_identifier`), active/historical orders, append-only order observations, immutable deals, account-scoped risk-ledger entries, and a Cloud Core heartbeat.

The caller must explicitly pass `positions_complete=True`. The default is false and the repository rejects an incomplete position snapshot before opening a database connection; an MT5 API failure must never be treated as an empty book. `history_complete` defaults false and is retained in the heartbeat/fingerprint; the caller must prove the requested broker history range is complete before marking it true. Partial deal batches may be persisted for audit, but the risk engine must remain in `SAFE_HOLD` until history is complete.

Position ticket and MT5 position identifier are stored separately; deal `position_id` must never be assumed equal to the current position ticket. A repeated deal ticket with different immutable contents aborts the entire transaction. A repeated risk idempotency key must match its stored content. A stale snapshot is rejected. Reusing an account snapshot timestamp with a different evidence fingerprint is rejected. Every write is committed together; any exception rolls back the full batch.

The MT5 deal-type mapping follows the standard MT5 enumeration: balance, credit, correction and bonus deal types are classified as cash flows; known commission/charge/interest types are non-trading costs; buy/sell are trading; unknown types remain `OTHER` so the risk calculator can fail closed. This mapping must be qualified against the connected broker's MT5 constants before using the ledger to authorize demo execution.

## Security and permissions

The schema is not exposed through PostgREST. Migrations create a non-login,
non-superuser `trader_eye_backend` group with no database/role creation and no
RLS bypass. The group receives only the required SELECT/INSERT table privileges
and column-level UPDATE for a small set of observation fields. Explicit RLS
policies target only this group on the ingestion tables, including
`market_quotes`. It receives no DELETE, DDL, execution-intent, or
broker-order-submission privilege. `anon` and `authenticated` have no schema
usage. The service-role API key is not used by this adapter.

The Cloud Core HTTP ingress authenticates agent requests with HMAC-SHA256 and a per-agent key, a 30-second timestamp window, and a monotonic request sequence persisted atomically in `agent_heartbeats`. The Windows Agent sender signs the exact body and stores its increasing sequence in a local SQLite WAL database. The database sequence reservation and broker snapshot batch share one transaction, so replay rejection rolls back all writes. PostgreSQL RLS independently binds every query to `session_user` through the private `agent_principals` table; the Cloud Core selects a dedicated connection URL only after authenticating the Agent ID.

## Verification status

- GitHub CI, Package Check and Security passed on commit
  `1575f5ef07bd57777610eb93ae9dafffeecf302a`: Ruff, mypy (33 source files),
  97 tests, source/wheel build, dependency audit and secret scan.
- Supabase verified `trader_eye_backend` has `rolsuper=false`,
  `rolcreatedb=false`, `rolcreaterole=false`, `rolcanlogin=false` and
  `rolbypassrls=false`.
- Supabase verified `anon` and `authenticated` have no schema usage; the
  backend group has only its intended column/table grants, no DELETE, no
  execution-intent access, and explicit RLS policies for ingestion.
- Supabase Security/Performance/Health Advisor returned no warning-level
  issues after the migrations.
- A real authenticated write/read smoke test remains blocked until the
  operator provisions the restricted LOGIN role and stores its connection URL
  in the Cloud Core secret manager. Supabase MCP administration access does not
  prove that the deployed Cloud Core runtime can connect.

This adapter is persistence-only. It does not submit, modify, cancel, or close
broker orders and does not enable demo or live execution.


## Health and readiness endpoints

The optional HTTP API exposes `GET /internal/health/live` for process liveness and `GET /internal/health/ready` for database readiness. Readiness does not merely run `SELECT 1`: it verifies every configured Agent connection maps to the exact Agent ID and one enabled account, `current_user = session_user`, the role is LOGIN+INHERIT and a member of `trader_eye_backend` with SET ROLE disabled, is neither superuser nor RLS-bypass, cannot create databases/roles/schemas or delete rows, has the required account/snapshot/risk-state SELECT+INSERT privileges, and every private-schema table has RLS enabled. Failure returns HTTP 503 with a generic response; database details are not disclosed. Keep these endpoints behind the same internal network/TLS ingress restrictions as the ingestion API.


## Account risk state audit snapshots

Migration `20261224132927_add_account_risk_state_snapshots` adds the append-only `trader_eye.account_risk_states` table. Cloud ingestion stores the Windows Agent's policy-bound AccountRiskState in the same transaction as the broker account/positions/orders/deals snapshot. It records policy identity/version, status/reasons, account currency/equity/margin utilization, daily loss, drawdown, open-position risk, remaining capacity and new-trade budget, plus a canonical evidence hash and source agent.

The persistence boundary checks that the reported risk state matches the broker account currency/equity/margin and observed open-position count, is contemporaneous with the snapshot, and that READY requires complete broker history and positions. SAFE_HOLD must carry reasons and a zero new-trade budget. Conflicting evidence at the same account/timestamp aborts the transaction.

This table is an audit record of the Agent's calculation, not a Cloud-side trading authorization. The Cloud Core does not trust an Agent-reported READY state as permission to submit orders; an independent server-side Risk Authority and a separately gated execution service are still required.


## Red Team remediation — tenant isolation (implementation staged; production unverified)

The source migration now replaces the broad policies with account/Agent predicates derived from PostgreSQL `session_user` and a private `agent_principals` mapping. Cloud Core persistence now selects a dedicated PostgreSQL URL by authenticated Agent ID, and startup requires exact equality between Agent-key and database-URL maps. The production Supabase database has not yet received this migration, and the new cross-account CI suite is pending; therefore production tenant isolation remains unverified and multi-account runtime must remain disabled until all gates pass.

## Residual threat boundary — full Cloud Core compromise

Per-Agent PostgreSQL principals prevent a query running on Agent A's connection from reading or changing Agent B's rows, even if application code accidentally supplies the wrong account ID. They also prevent a caller-controlled GUC or `SET ROLE` from changing that connection's mapped identity. They do **not**, by themselves, contain a full Cloud Core process/host compromise: the current single Cloud Core process is configured with the full Agent-key map and the full per-Agent database-URL map, so a process-level attacker could obtain other Agents' credentials. Treat the migration as database-enforced connection isolation and SQL-injection blast-radius reduction, not as complete host-compromise isolation. The remaining high-assurance control is per-Agent worker/process isolation with one Agent's secrets per worker (or an independently authorized credential broker), followed by cross-worker penetration tests. Do not mark the original P1 threat fully closed until that boundary is implemented and tested.
