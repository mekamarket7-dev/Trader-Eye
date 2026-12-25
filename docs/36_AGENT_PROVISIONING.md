# Windows Agent identity provisioning

This runbook provisions one database-authenticated Agent identity after the operator has a Demo account. It does not create a broker account, enable MT5 order submission, or deploy a service.

## Security model

- One Agent ID maps to exactly one broker identity in `trader_eye.agent_principals`.
- One dedicated PostgreSQL LOGIN role is generated per Agent. It is a member of `trader_eye_backend`, but is explicitly `NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`.
- The database resolves identity from PostgreSQL `session_user`; no caller-controlled custom GUC or shared runtime LOGIN is used.
- HMAC authenticates the HTTPS ingress request. PostgreSQL role identity and RLS independently constrain database access.
- MT5 stays READ_ONLY. This provisioning does not add order-send, modify, or close operations.

## Operator prerequisites

1. A Supabase direct PostgreSQL connection string with permission to create a role, grant `trader_eye_backend`, and insert into `trader_eye.agent_principals`.
2. A broker Demo account, with exact broker display name, server name, numeric login, and account currency.
3. Python 3.11+ and the repository PostgreSQL extra.

Do not use the Supabase transaction pooler for the dedicated Agent URL. The script deliberately rejects the known Supabase pooler hostname form. Do not paste credentials into chat, source files, shell history, or GitHub Actions logs.

## Provision one Agent

From a trusted local checkout of `main`:

```powershell
python -m pip install -e ".[postgres]"
$env:TRADER_EYE_PROVISIONING_DATABASE_URL = "<SUPABASE_DIRECT_POSTGRES_URL>"
python scripts/provision_agent_principal.py `
  --agent-id windows-primary `
  --broker-name "<EXACT BROKER NAME>" `
  --server-name "<EXACT MT5 SERVER>" `
  --login-id <DEMO_LOGIN_NUMBER> `
  --account-currency "<ACCOUNT_CURRENCY>"
Remove-Item Env:TRADER_EYE_PROVISIONING_DATABASE_URL
```

The generated bundle is written to `.secrets/trader-eye-windows-primary.json`, created with owner-only permissions where the OS supports POSIX permissions. The path is excluded by the repository's `.gitignore` rule for `.secrets/`. The script refuses to overwrite an existing bundle.

The script:
- validates the requested account identity;
- derives a deterministic PostgreSQL role name from the Agent ID;
- refuses a role-name collision not owned by that Agent;
- creates or rotates only that Agent's role password;
- grants only the existing backend role;
- inserts the exact Agent-to-broker mapping, rejecting account reuse by another Agent;
- verifies role attributes and membership;
- generates a random 384-bit HMAC secret;
- writes the Cloud Core and Windows Agent configuration bundle without printing secret values.

If the script fails, inspect the error and database transaction; do not manually weaken RLS or grant broad table access.

## Runtime configuration

Set these as sealed/secret Railway service variables for Cloud Core:

- `TRADER_EYE_AGENT_DATABASE_URLS_JSON`
- `TRADER_EYE_AGENT_KEYS_JSON`

The JSON values are stored inside the local secret bundle under `cloud_core`. Upload their values through Railway's secret-variable UI or the connected secret manager. Do not commit the bundle.

On the Windows Agent, configure `TRADER_EYE_AGENT_ID` and `TRADER_EYE_CLOUD_URL`, then store the HMAC key interactively in Windows Credential Manager:

```powershell
python -m pip install -e ".[windows-secrets]"
python -m trader_eye_agent.secret_store set cloud-agent-hmac
```

Paste the base64 value from the local secret bundle at the hidden prompt twice. The command stores it for the current Windows user; the Agent reads it from Credential Manager when `TRADER_EYE_CLOUD_URL` is set. Do not set `TRADER_EYE_AGENT_HMAC_KEY_B64` persistently unless using a controlled temporary setup.

The Cloud Core URL is filled after its separate service has been deployed and its HTTPS health endpoints have passed.

## Acceptance checks

Provisioning is not considered complete until all checks pass:

1. Cloud Core startup verifies exact equality between Agent IDs in HMAC keyring and dedicated database URLs.
2. `/internal/health/ready` returns ready only after every configured Agent's database role is confirmed against `agent_principals`.
3. Authenticated snapshot and closed-bar ingestion succeed for the Demo identity.
4. Replayed sequence is rejected with HTTP 409; invalid signature and unknown Agent are rejected with HTTP 401.
5. A second Agent cannot read or write the first Agent's account, positions, orders, deals, risk state, or market bars.
6. Removing or rotating the HMAC key invalidates old signatures; rotating the database password invalidates the old connection URL.
7. The Windows Agent reconnects after restart with durable monotonic sequence state and reconciles the cloud cursor without duplicate or missing closed bars.

Until the Demo qualification is complete, leave the Agent in READ_ONLY and do not enable order submission.
