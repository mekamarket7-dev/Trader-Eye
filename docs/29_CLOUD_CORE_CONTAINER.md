# Cloud Core container deployment

## Build

From the repository root:

```bash
docker build -f Dockerfile.cloud-core -t trader-eye-cloud-core:local .
```

The image installs only the Cloud Core runtime extras and runs as the unprivileged UID 10001. It does not copy environment files, SQLite state, Git history, test artifacts or local secrets into the image.

## Runtime configuration

Inject the following through the deployment platform's secret manager:

- `TRADER_EYE_DATABASE_URL`: PostgreSQL TLS URL for the restricted `trader_eye_runtime` login.
- `TRADER_EYE_AGENT_KEYS_JSON`: agent-specific base64 HMAC keys bound to exact account login/server/currency.

Do not pass secrets as Docker build arguments, bake them into the image, or place them in Compose files committed to Git. The image does not require or accept a service-role API key.

## Network and health

The container listens on port 8080. It binds to 0.0.0.0 inside the container; it must not be exposed directly to the public internet. Put it on a private network behind a TLS-terminating ingress/reverse proxy with request-size limits, rate limiting, network allowlists and access logs that redact authorization/signature headers.

- `GET /internal/health/live`: process liveness; used by Docker HEALTHCHECK.
- `GET /internal/health/ready`: database and least-privilege readiness; configure the orchestrator's readiness probe against this endpoint.

A healthy liveness probe does not mean the database is ready. Readiness stays HTTP 503 until the exact restricted runtime login and RLS/grants are correct.

## Deployment acceptance still required

The Dockerfile is a deployment artifact, not evidence that Cloud Core is deployed. Before accepting production:
1. Build the image in the target CI/registry and scan it.
2. Provision the restricted database login and secret-manager values.
3. Deploy behind private TLS ingress and verify readiness returns 200.
4. Send one authenticated DEMO snapshot and verify all rows commit in a single transaction.
5. Replay the same sequence and confirm it is rejected without partial writes.
6. Verify logs redact credentials/signatures and restart behavior preserves idempotency.
7. Confirm the service has no broker order-submission endpoint.

The real database write/read smoke test and deployment are still pending.
