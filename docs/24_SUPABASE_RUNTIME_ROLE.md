# Supabase PostgreSQL runtime role provisioning

Trader Eye's `trader_eye` schema remains private and is not added to the PostgREST exposed-schema list. Cloud Core connects to PostgreSQL directly over TLS using a dedicated, restricted login role. Do not use a service-role API key or the Supabase `postgres` superuser as the application's long-running runtime credential.

The migrations create the non-login privilege group `trader_eye_backend`, apply column-level grants, and add explicit RLS policies for that group only on the ingestion tables. The role is not a superuser, cannot create databases or roles, cannot bypass RLS, and cannot log in directly. It has no DELETE or execution-intent permissions. It may insert market quotes and atomically reserve an increasing `last_request_sequence` for each agent heartbeat.

Migration `20261224193053_create_trader_eye_runtime_login_template` now creates `trader_eye_runtime` as a **NOLOGIN** role and grants membership in `trader_eye_backend`. The role was verified in Supabase: INHERIT=true, all superuser/role/database/replication/BYPASSRLS flags=false, schema usage and required snapshot insert/select are inherited, while execution-intent insert and broker-order delete are denied.

Before deployment, an operator must generate a strong unique password in a password manager and enable login in the Supabase SQL editor. Run the following, replacing `<GENERATED_SECRET>` locally. Never send that password through ChatGPT, commit it, or place it in `.env.example`:

```sql
ALTER ROLE trader_eye_runtime
  LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
  PASSWORD '<GENERATED_SECRET>';
```

Do not run this until the matching database URL is ready to be stored in the Cloud Core deployment platform's secret manager. If the role already has LOGIN enabled, rotate its password through the password manager and update the runtime secret atomically. Use the Supabase Connect dialog to obtain the actual direct or session-pooler host and port. The connection URL must use `sslmode=require` at minimum; prefer `verify-full` when the root certificate is configured. For an IPv4-only host without the IPv4 add-on, use the session pooler. The shared transaction pooler is not intended for this persistent backend connection.

Set `TRADER_EYE_DATABASE_URL` only in the Cloud Core runtime secret store. For a session pooler, use the exact host/port shown by Supabase and the username format required by the Connect dialog (normally `trader_eye_runtime.<project-ref>`). The application adds `sslmode=require` if omitted and rejects plaintext SSL modes. The database password is never logged or serialized.

The login role inherits the group's table privileges and RLS policies. The group has only SELECT/INSERT on required evidence tables and column-level UPDATE on last-seen/account-kind, position current-state, order observation, heartbeat and request-sequence fields. It has no DELETE, schema DDL, role-management, execution-intent, or broker-order-submission privilege. Expand grants only in a separate reviewed migration when a specific backend component requires them.

## Verification boundary

Unit tests use an injected DB-API fake and verify parameterized SQL, transaction commit/rollback, idempotency keys, TLS URL validation, and refusal to persist incomplete position snapshots. Cloud Core readiness verifies that the connected identity is exactly `trader_eye_runtime`, is a LOGIN role with INHERIT enabled, is a member of `trader_eye_backend`, has the required SELECT/INSERT and exact column-level UPDATE grants, has no table-wide UPDATE/DELETE, and cannot alter sensitive account/order/agent identity fields. A real authenticated write/read smoke test still requires the operator to provision the runtime login and store its connection URL in the deployed Cloud Core secret manager.
