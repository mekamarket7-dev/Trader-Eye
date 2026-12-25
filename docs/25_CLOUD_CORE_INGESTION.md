# Cloud Core Authenticated Agent Ingestion

## Runtime

Install both optional extras in the trusted Cloud Core environment:

```bash
python -m pip install -e ".[postgres,cloud]"
```

Provision:
- `TRADER_EYE_AGENT_DATABASE_URLS_JSON` (or `_FILE`) as a JSON object mapping each Agent ID to its own dedicated PostgreSQL TLS LOGIN URL;
- `TRADER_EYE_AGENT_KEYS_JSON` (or `_FILE`) as a JSON object mapping the same Agent IDs to account-bound credential objects. Each object must contain exactly `secret_b64`, `account_login`, `broker_server`, and `account_currency`. The key is a unique base64-encoded random HMAC secret of at least 32 bytes. The login, server and deposit currency are an allowlist; the API rejects a signed snapshot from any other account before persistence.

Neither secret belongs in the Windows Agent package, `.env.example`, GitHub source, or a chat. Each Windows Agent receives only its own HMAC key through protected local secret storage. Do not reuse a key across agents.

Start the ASGI application through the Uvicorn factory:

```bash
uvicorn --factory trader_eye_cloud_core.http_api:create_app_from_environment --host 127.0.0.1 --port 8080
```

Place it behind a TLS-terminating reverse proxy or managed HTTPS ingress. Do not expose the plain Uvicorn listener directly to the public internet. Apply gateway rate limits and network restrictions before production.

## Request authentication

The endpoint is `POST /internal/v1/mt5/snapshot` and accepts JSON only. The client supplies:

- `X-Trader-Eye-Agent-Id`
- `X-Trader-Eye-Timestamp` (Unix seconds)
- `X-Trader-Eye-Nonce` (random hexadecimal nonce)
- `X-Trader-Eye-Sequence` (strictly increasing per-agent integer)
- `X-Trader-Eye-Signature` (HMAC-SHA256 hex)

The signature authenticates the agent ID, timestamp, nonce, sequence and SHA-256 hash of the exact request body. Clock skew is limited to 30 seconds and the body limit is 2 MB. The persistent `agent_heartbeats.last_request_sequence` update is atomic in the same database transaction as snapshot persistence. Replayed or out-of-order sequences are rejected and the whole batch is rolled back.

The Windows Agent now includes an HTTPS-only sender, a local SQLite WAL sequence counter, exact-body HMAC signing and no automatic retry/redirect behavior. It sends account state, symbol specifications, current quotes, positions, orders and the requested UTC-day history window. If Cloud Core is not configured, it remains local-only. If a cloud send fails, the local hash-chained journal is preserved and the run reports that cloud acceptance was not confirmed.

The endpoint rejects incomplete position snapshots. The caller marks the position snapshot complete only after MT5 successfully returns it. Broker history is deliberately marked incomplete until the selected terminal/account history window has been independently qualified. This keeps the risk engine in `SAFE_HOLD`; a successful API response alone is not evidence that the broker returned the entire history.

## Security boundary and limitations

- Production Migration 14 is applied. Every Agent must connect as its own non-superuser, non-BYPASSRLS LOGIN role, with restricted INHERIT membership in `trader_eye_backend`, SET ROLE disabled, no extra role memberships, and an exact `agent_principals` mapping. RLS resolves identity from PostgreSQL `session_user`; caller-controlled session variables are not used.
- HMAC authenticates the agent process; it does not by itself prove a human operator's identity. Sensitive operator commands need a separate authorization and confirmation workflow.
- Each agent credential is bound to one exact broker login and server plus its deposit currency. This prevents a valid agent key from silently switching to another account. Multi-user rollout still requires an audited key rotation/revocation workflow, independent worker/process isolation for Agent secrets, and a tenant-level ownership model.
- The API is an ingestion endpoint only. It has no broker order-send/modify/close route and always records `READ_ONLY` mode.
- The actual Windows/MT5 sender has not yet been exercised on the owner's terminal. Migration 14 is applied, but no Agent LOGIN principal/mapping has yet been provisioned; secret-manager configuration, TLS ingress, rate limiting, authenticated database write/read/replay smoke testing and account-level allowlisting remain acceptance work.
- Never delete or roll back the local sequence database. If it is lost, re-enroll the agent with a new ID/key rather than resetting the server sequence.


## Account-bound keyring example

Store this structure only in the Cloud Core secret manager (replace the illustrative values with a real generated secret and the exact account identity). The key must not be shared between Windows Agents:

```json
{
  "windows-agent-primary": {
    "secret_b64": "<BASE64_RANDOM_SECRET_AT_LEAST_32_BYTES>",
    "account_login": 12345678,
    "broker_server": "Broker-Demo",
    "account_currency": "USD"
  }
}
```

A credential without the account fields is rejected at startup. A request signed by a valid key but carrying another account login, server or deposit currency is rejected with HTTP 401 before any database write.


## Authenticate before parsing

The HTTP API now delegates raw request processing to
`CloudIngestionService.ingest_raw`. It verifies the bounded body HMAC,
timestamp, nonce format and monotonic sequence envelope before decoding JSON.
Malformed or unauthenticated bodies are never forwarded to the repository.
The API retains generic client errors and does not expose database or signature
details in responses.
