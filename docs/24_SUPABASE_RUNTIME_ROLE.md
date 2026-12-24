# Supabase PostgreSQL runtime role provisioning

Trader Eye's `trader_eye` schema remains private and is not added to the PostgREST exposed-schema list. Cloud Core connects to PostgreSQL directly over TLS using a dedicated, restricted login role. Do not use a service-role API key or the Supabase `postgres` superuser as the application's long-running runtime credential.

The migration creates the non-login privilege group `trader_eye_backend`. After applying it, an operator should generate a strong unique password in a password manager and run the following in the Supabase SQL editor, replacing `<GENERATED_SECRET>` locally. Never send that password through ChatGPT, commit it, or place it in `.env.example`:

```sql
CREATE ROLE trader_eye_runtime
  LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
  PASSWORD '<GENERATED_SECRET>';
GRANT trader_eye_backend TO trader_eye_runtime;
```

If the login role already exists, inspect its attributes and grant membership rather than creating a duplicate. Use the Supabase Connect dialog to obtain the actual direct or session-pooler host and port. The connection URL must use `sslmode=require` at minimum; prefer `verify-full` when the root certificate is configured. For an IPv4-only host without the IPv4 add-on, use the session pooler. The shared transaction pooler is not intended for this persistent backend connection.

Set `TRADER_EYE_DATABASE_URL` only in the Cloud Core runtime secret store. For a session pooler, use the exact host/port shown by Supabase and the username format required by the Connect dialog (normally `trader_eye_runtime.<project-ref>`). The application adds `sslmode=require` if omitted and rejects plaintext SSL modes. The database password is never logged or serialized.

The role can read/insert only the required broker evidence and has column-level UPDATE privileges for account heartbeat timestamps, position current-state flags, order observation fields, and agent heartbeat fields. It has no DELETE, schema DDL, role-management, execution-intent, or broker-order-submission privilege. Expand grants only in a separate reviewed migration when a specific backend component requires them.

## Verification boundary

Unit tests use an injected DB-API fake and verify parameterized SQL, transaction commit/rollback, idempotency keys, and TLS URL validation. A real authenticated write/read smoke test still requires the operator to provision the runtime login and store the connection URL in the deployed Cloud Core secret manager.
