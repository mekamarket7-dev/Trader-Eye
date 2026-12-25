# Database-enforced account isolation

## Security boundary

Trader Eye now requires one PostgreSQL LOGIN principal per Windows Agent/account. Each login inherits the restricted `trader_eye_backend` privilege group with `INHERIT TRUE, SET FALSE`. PostgreSQL's `session_user` is the identity used by RLS helper functions; a caller cannot replace it by changing a custom GUC or by using `SET ROLE`.

The private `trader_eye.agent_principals` table binds:
- immutable Agent ID;
- exact database role name;
- broker name and server;
- broker login ID;
- deposit currency.

The RLS helper functions are SECURITY DEFINER with a fixed search_path, expose only the current session's mapped identity, and are executable only by the restricted backend group. The mapping table itself is not readable or writable by runtime roles.

## Provisioning model

The database migration creates the mapping table and replaces permissive backend policies. It does not create login roles or passwords automatically. For each Agent, an operator must:

1. Create a unique PostgreSQL LOGIN role named `trader_eye_agent_<stable_suffix>` with no superuser, no role/database creation, no replication and no RLS bypass.
2. Grant membership in `trader_eye_backend` using `WITH INHERIT TRUE, SET FALSE`.
3. Pre-provision the matching `trader_eye.broker_accounts` row as the database operator. This is required because readiness intentionally fails until the principal resolves to an enabled account.
4. Insert one mapping row in `trader_eye.agent_principals` matching the exact Agent ID, database role, broker name/server/login/currency.
5. Store that Agent's dedicated PostgreSQL URL in the Cloud Core secret manager under the Agent ID. Never commit URLs or passwords.

Example operator SQL (replace every placeholder locally; do not paste secrets into chat or Git):

```sql
CREATE ROLE trader_eye_agent_<stable_suffix>
  LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
  PASSWORD '<GENERATED_SECRET>';

GRANT trader_eye_backend TO trader_eye_agent_<stable_suffix>
  WITH INHERIT TRUE, SET FALSE;

INSERT INTO trader_eye.broker_accounts
  (broker_name, server_name, login_id, account_currency, account_kind)
VALUES
  ('MetaTrader 5', '<BROKER_SERVER>', <BROKER_LOGIN>, '<CURRENCY>', 'UNKNOWN')
ON CONFLICT (broker_name, server_name, login_id) DO NOTHING;

INSERT INTO trader_eye.agent_principals
  (agent_id, database_role_name, broker_name, server_name, login_id, account_currency)
VALUES
  ('<AGENT_ID>', 'trader_eye_agent_<stable_suffix>', 'MetaTrader 5',
   '<BROKER_SERVER>', <BROKER_LOGIN>, '<CURRENCY>');
```

Do not enable the old shared `trader_eye_runtime` login. It remains NOLOGIN and is not an account isolation identity.

## Required Cloud Core contract

Cloud Core must resolve the dedicated database URL by authenticated Agent ID and use that connection for the entire transaction. It must not accept a database role name or URL from the HTTP request body. Readiness must test every configured Agent URL and confirm that `session_user`, `trader_eye.current_agent_id()`, and the configured Agent ID match.

## Acceptance tests

The migration is not considered qualified until PostgreSQL integration tests prove:
- Agent A can read/write its own broker account and account rows;
- Agent A cannot SELECT Agent B's account, snapshots, orders, positions, deals, risk ledger, risk states, quotes or bars;
- Agent A cannot INSERT or UPDATE rows bound to Agent B;
- Agent A cannot change its effective identity through custom GUCs or `SET ROLE`;
- an unmapped login receives no account rows and cannot create a broker account;
- all existing least-privilege grants remain intact.

Production application of this migration and creation of Agent LOGIN roles require a separate explicit operator approval. No broker order execution is introduced by this change.

## Residual threat boundary — full Cloud Core compromise

Per-Agent PostgreSQL principals prevent a query running on Agent A's connection from reading or changing Agent B's rows, even if application code accidentally supplies the wrong account ID. They also prevent a caller-controlled GUC or `SET ROLE` from changing that connection's mapped identity. They do **not**, by themselves, contain a full Cloud Core process/host compromise: the current single Cloud Core process is configured with the full Agent-key map and the full per-Agent database-URL map, so a process-level attacker could obtain other Agents' credentials. Treat the migration as database-enforced connection isolation and SQL-injection blast-radius reduction, not as complete host-compromise isolation. The remaining high-assurance control is per-Agent worker/process isolation with one Agent's secrets per worker (or an independently authorized credential broker), followed by cross-worker penetration tests. Do not mark the original P1 threat fully closed until that boundary is implemented and tested.
