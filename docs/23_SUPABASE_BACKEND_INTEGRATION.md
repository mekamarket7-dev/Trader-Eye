# Supabase Private PostgreSQL Integration

## Architecture and trust boundary

Cloud Core writes to Supabase PostgreSQL using a dedicated database login that inherits the non-login `trader_eye_backend` privilege group. The `trader_eye` schema remains private and is not added to PostgREST's exposed schemas. This avoids broadening the Data API surface and avoids putting a service-role API key in a client or desktop agent. The Windows Agent should authenticate to Cloud Core; only Cloud Core receives the database connection secret.

The connection uses `TRADER_EYE_DATABASE_URL`, TLS, parameterized SQL, and a bounded connection timeout. The adapter lazily imports psycopg, so the core package and Linux CI do not require a PostgreSQL driver unless the `postgres` extra is installed.

## Installation and configuration

Install the backend extra:

```bash
python -m pip install -e ".[postgres]"
```

Provision the restricted runtime login using `docs/24_SUPABASE_RUNTIME_ROLE.md`, then store the connection URL as a secret in the Cloud Core runtime. Never commit it, put it in `.env.example`, or send it in chat. The code rejects plaintext SSL modes and adds `sslmode=require` when no SSL mode is supplied. Prefer `verify-full` with the Supabase root certificate when the deployment has it configured.

## Persisted evidence

`PostgresBrokerSnapshotRepository.sync_snapshot` writes one account snapshot transactionally, including:

- broker account identity and account snapshot;
- versioned symbol specifications;
- current open-position observations (older observations are marked not current);
- active and historical order states plus append-only order observations;
- immutable broker deals;
- account-scoped, idempotent risk-ledger entries derived from each deal;
- Cloud Core heartbeat and the caller-provided history/position completeness flags.

The caller must explicitly pass `positions_complete=True`. The default is false
and the repository rejects an incomplete position snapshot before opening a
database connection; an MT5 API failure must never be treated as an empty book.
`history_complete` defaults false and is retained in the heartbeat/fingerprint;
the caller is responsible for proving the requested broker history range is
complete before marking it true. Partial deal batches may be persisted for
audit, but the risk engine must remain in `SAFE_HOLD` until history is complete.

A repeated deal ticket with different immutable contents aborts the entire
transaction. A repeated risk idempotency key must match its stored content.
A stale snapshot is rejected. Reusing an account snapshot timestamp with a
different evidence fingerprint is rejected. Every write is committed together;
any exception rolls back the full batch.

The MT5 deal-type mapping follows the standard MT5 enumeration: balance,
credit, correction and bonus deal types are classified as cash flows; known
commission/charge/interest types are non-trading costs; buy/sell are trading;
unknown types remain `OTHER` so the risk calculator can fail closed. This
mapping must be qualified against the connected broker's MT5 constants before
using the ledger to authorize demo execution.

## Security and permissions

The migrations grant only `USAGE` on the private schema, SELECT/INSERT on the
required evidence tables, and column-level UPDATE on the small set of mutable
observation fields required for ingestion. The role has no DELETE, DDL, role
management, execution-intent mutation, or broker order-submission privilege.
No `anon` or `authenticated` privileges are added. The service-role API key
is not used by this adapter.

## Verification status

Unit tests exercise the SQL adapter with an injected fake DB-API connection,
including TLS URL validation, parameterized statements, commit/rollback,
incomplete-position rejection, and account-scoped idempotency keys. The GitHub
CI suite verifies packaging, types, lint, tests and security scans. A real
Supabase authenticated write/read smoke test is still blocked until the
operator provisions the restricted login and stores its connection URL in the
Cloud Core secret manager. Supabase MCP access proves database administration
connectivity, not that the deployed Cloud Core runtime can connect.

This adapter is persistence-only. It does not submit, modify, cancel, or close
broker orders and does not enable demo or live execution.
