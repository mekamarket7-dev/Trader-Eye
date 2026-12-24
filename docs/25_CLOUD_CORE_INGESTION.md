# Cloud Core Authenticated Agent Ingestion

## Runtime

Install both optional extras in the trusted Cloud Core environment:

```bash
python -m pip install -e ".[postgres,cloud]"
```

Provision:
- `TRADER_EYE_DATABASE_URL` using the restricted `trader_eye_runtime` database login;
- `TRADER_EYE_AGENT_KEYS_JSON` as a JSON object mapping each provisioned agent ID to a base64-encoded random HMAC key of at least 32 bytes.

Neither secret belongs in the Windows Agent package, `.env.example`, GitHub source, or a chat. Each Windows Agent receives only its own HMAC key through its protected local secret store. Do not reuse a key across agents.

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

The endpoint rejects incomplete position snapshots. The caller must only mark broker history complete after it has verified the requested history range. The repository persists account, symbol specifications, quotes, positions, active/historical orders, deals, risk-ledger entries and heartbeat state in one transaction.

## Security boundary and limitations

- The Cloud Core database role has only the ingestion table/column privileges and backend-targeted RLS policies described in `docs/23_SUPABASE_BACKEND_INTEGRATION.md`.
- HMAC authenticates the agent process; it does not by itself prove a human operator's identity. Sensitive operator commands need a separate authorization and confirmation workflow.
- The initial keyring is agent-scoped, not yet tenant/account scoped. Before multi-user rollout, bind each agent key to an explicit allowed broker account identity and rotate/revoke keys through an audited provisioning process.
- The API is an ingestion endpoint only. It has no broker order-send/modify/close route and always records `READ_ONLY` mode.
- The local Windows Agent sender, persistent local request-sequence counter, TLS deployment, rate limiting, key rotation, and real authenticated write/read smoke test remain acceptance work.
