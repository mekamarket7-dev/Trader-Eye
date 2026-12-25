# Cloud Core container deployment

## Build

```bash
docker build -f Dockerfile.cloud-core -t trader-eye-cloud-core:local .
```

The image installs only Cloud Core runtime extras, runs as UID 10001, and excludes local state, Git history, test artifacts, and secrets.

## Runtime secrets

Inject these through the deployment platform's secret manager:

- `TRADER_EYE_AGENT_DATABASE_URLS_JSON` or `TRADER_EYE_AGENT_DATABASE_URLS_JSON_FILE`: JSON map of Agent ID to that Agent's dedicated PostgreSQL TLS LOGIN URL.
- `TRADER_EYE_AGENT_KEYS_JSON` or `TRADER_EYE_AGENT_KEYS_JSON_FILE`: JSON map of the same Agent IDs to account-bound HMAC credentials.

The maps must have exactly the same Agent IDs. Each PostgreSQL LOGIN principal must be a non-superuser, non-BYPASSRLS role with INHERIT membership in `trader_eye_backend`, SET ROLE disabled, no other role memberships, no DELETE/DDL privileges, and an exact row in `trader_eye.agent_principals`. The mapping binds Agent ID to broker name, server, login ID, and deposit currency. The Cloud Core readiness check verifies the database-authenticated `session_user` mapping and privileges.

Production Supabase has Migration 14 applied. The shared `trader_eye_runtime` role is NOLOGIN and is not a runtime credential. Do not use a service-role key. Never pass secrets as build arguments, commit them, or place them in chat.

## Network and health

The container listens on port 8080. Expose it only behind TLS ingress/reverse proxy with request-size limits, rate limiting, network allowlists, and logs that redact HMAC/signature headers. Do not expose plain Uvicorn directly to the public internet.

- `GET /internal/health/live`: process liveness.
- `GET /internal/health/ready`: all Agent database connections and security posture.

Readiness must remain 503 until every configured Agent connection passes the principal, mapping, grant, and RLS checks.

## Production acceptance

1. Provision a dedicated PostgreSQL LOGIN role and mapping for each real Agent; store its URL in the platform secret manager.
2. Configure matching account-bound HMAC credentials and store them in the secret manager.
3. Deploy the service from the Trader Eye repository's `main` branch in a dedicated Trader Eye infrastructure project (do not reuse the MyTwin service/project).
4. Verify readiness returns 200 and inspect redacted logs.
5. Send an authenticated DEMO snapshot; verify all rows commit atomically.
6. Replay the same sequence; verify rejection with no partial writes.
7. Restart Cloud Core and verify sequence/idempotency persistence.
8. Confirm the service exposes no broker order-submission endpoint.

Migration 14 is applied, but no Agent LOGIN principal/mapping has been provisioned, no Agent URLs/HMAC keys are configured, and no authenticated runtime write/read/replay test has passed. The current Railway project discovered in the connected account contains a service named `MY-TWIN-PRO`; it is not a Trader Eye deployment target and must not be repurposed.
