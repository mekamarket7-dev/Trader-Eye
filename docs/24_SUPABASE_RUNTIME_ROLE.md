# Supabase PostgreSQL runtime role provisioning

Trader Eye's `trader_eye` schema remains private and is not exposed through PostgREST. The non-login `trader_eye_backend` role is a least-privilege privilege group, not a shared application login.

## Required identity model

After migration `20261225010000_enforce_database_principal_account_isolation` is applied, each Windows Agent/account must use a distinct PostgreSQL LOGIN role. The RLS policies resolve the identity from PostgreSQL `session_user` and the private `trader_eye.agent_principals` mapping. A shared `trader_eye_runtime` login is not permitted because it cannot identify which account owns a query. The legacy `trader_eye_runtime` role remains NOLOGIN.

Use the exact provisioning sequence and SQL template in `docs/40_DATABASE_TENANT_ISOLATION.md`. For every Agent:
- create one restricted LOGIN role;
- grant `trader_eye_backend` membership with `INHERIT TRUE, SET FALSE`;
- bind the role to exactly one Agent ID and broker account identity in `trader_eye.agent_principals`;
- store the role's TLS PostgreSQL URL under that Agent ID in the Cloud Core secret manager.

Never grant SUPERUSER, BYPASSRLS, CREATEDB, CREATEROLE, REPLICATION, DELETE, or DDL privileges. Do not use Supabase `service_role` or the `postgres` superuser as a runtime credential. Never send passwords or connection URLs through chat or commit them to Git.

## Cloud Core secret configuration

Set `TRADER_EYE_AGENT_DATABASE_URLS_JSON` (or its mounted-file equivalent) to a JSON object whose keys exactly match the Agent IDs in `TRADER_EYE_AGENT_KEYS_JSON`. Each value is that Agent's dedicated PostgreSQL connection URL. Both maps must have exactly the same keys. The application rejects a mismatch and chooses the database URL from the authenticated Agent ID; it never accepts a database role or URL from the HTTP body.

Every URL must use TLS. The adapter rejects plaintext SSL modes and defaults to `sslmode=require` if no mode is present. Prefer `verify-full` when the root certificate is configured. Use the exact direct or session-pooler host and username format supplied by the Supabase Connect dialog.

Example shape (placeholders only):

```json
{
  "owner-windows-01": "postgresql://trader_eye_agent_owner:REDACTED@HOST:PORT/postgres?sslmode=require"
}
```

## Readiness and verification

Cloud Core readiness checks every configured Agent connection and requires:
- `current_user = session_user`;
- `trader_eye.current_agent_id()` equals the configured Agent ID;
- `trader_eye.current_agent_account_id()` resolves to one enabled account;
- LOGIN + INHERIT, no superuser/BYPASSRLS/role/database creation/replication;
- membership in `trader_eye_backend` with SET ROLE disabled;
- all private-schema tables have RLS enabled;
- required SELECT/INSERT and column-level UPDATE privileges only;
- no table DELETE privileges.

The empty-database CI job rebuilds every migration on PostgreSQL 17 and runs cross-account RLS tests with two distinct database principals plus an unmapped principal. Production migration application and Agent LOGIN provisioning remain separate operator actions requiring explicit approval.
