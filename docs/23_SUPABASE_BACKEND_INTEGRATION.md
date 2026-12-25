# Supabase Private PostgreSQL Integration

## Architecture and trust boundary

Cloud Core writes to Supabase PostgreSQL using a dedicated database login that inherits the non-login `trader_eye_backend` privilege group. The `trader_eye` schema remains private and is not added to PostgREST's exposed schemas. This avoids broadening the Data API surface and avoids putting a service-role API key in a client or desktop agent. The Windows Agent authenticates to Cloud Core; only Cloud Core receives the database connection secret.

The connection uses `TRADER_EYE_DATABASE_URL`, TLS, parameterized SQL, and a bounded connection timeout. The adapter lazily imports psycopg, so the core package and Linux CI do not require a PostgreSQL driver unless the `postgres` extra is installed.

## Installation and configuration

Install the backend extra:

```bash
python -m pip install -e ".[postgres]"
```

Provision the restricted runtime login using `docs/24_SUPABASE_RUNTIME_ROLE.md`, then store the connection URL as a secret in the Cloud Core runtime. Never commit it, put it in `.env.example`, or send it in chat. The code rejects plaintext SSL modes and adds `sslmode=require` when no SSL mode is supplied. Prefer `verify-full` with the Supabase root certificate when the deployment has it configured.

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

The Cloud Core HTTP ingress authenticates agent requests with HMAC-SHA256 and
a per-agent key, a 30-second timestamp window, and a monotonic request sequence
persisted atomically in `agent_heartbeats`. The Windows Agent sender signs the
exact body and stores its increasing sequence in a local SQLite WAL database.
The database sequence reservation and broker snapshot batch share one
transaction, so replay rejection rolls back all writes.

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

The optional HTTP API exposes `GET /internal/health/live` for process liveness and `GET /internal/health/ready` for database readiness. Readiness does not merely run `SELECT 1`: it verifies that the connected role is exactly `trader_eye_runtime`, is neither superuser nor RLS-bypass, cannot create databases/roles/schemas or delete rows, has schema usage and the required account/snapshot SELECT+INSERT privileges, and that every table in the private `trader_eye` schema has RLS enabled. Failure returns HTTP 503 with a generic response; database details are not disclosed. Keep these endpoints behind the same internal network/TLS ingress restrictions as the ingestion API.


## Account risk state audit snapshots

Migration `20261224132927_add_account_risk_state_snapshots` adds the append-only `trader_eye.account_risk_states` table. Cloud ingestion stores the Windows Agent's policy-bound AccountRiskState in the same transaction as the broker account/positions/orders/deals snapshot. It records policy identity/version, status/reasons, account currency/equity/margin utilization, daily loss, drawdown, open-position risk, remaining capacity and new-trade budget, plus a canonical evidence hash and source agent.

The persistence boundary checks that the reported risk state matches the broker account currency/equity/margin and observed open-position count, is contemporaneous with the snapshot, and that READY requires complete broker history and positions. SAFE_HOLD must carry reasons and a zero new-trade budget. Conflicting evidence at the same account/timestamp aborts the transaction.

This table is an audit record of the Agent's calculation, not a Cloud-side trading authorization. The Cloud Core does not trust an Agent-reported READY state as permission to submit orders; an independent server-side Risk Authority and a separately gated execution service are still required.


## Red Team remediation — tenant isolation (P1, open)

The current backend policies include broad `USING (true)` / `WITH CHECK (true)` predicates on multiple account-bearing ingestion tables. The HMAC-to-account binding is currently enforced in Cloud Core application code, not independently by PostgreSQL RLS. `market_bars` currently checks only that `account_id` is non-NULL. This is not sufficient database-enforced tenant isolation. Do not treat the current policy set as an account-isolation boundary, and do not enable multi-account Cloud Core runtime until the remediation is merged and cross-account PostgreSQL tests prove SELECT/INSERT/UPDATE denial. A caller-supplied custom GUC is not an acceptable fix because a shared DB role can set it. The remediation design must bind each authenticated database session to a non-spoofable database principal/account mapping (or an equivalently strong DB-verified assertion), and preserve least-privilege grants.
