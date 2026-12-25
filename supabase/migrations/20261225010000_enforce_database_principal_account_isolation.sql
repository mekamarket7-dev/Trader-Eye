-- Enforce account isolation using a database-authenticated principal.
-- Every Windows Agent receives a dedicated LOGIN role. Do not use a shared runtime
-- login or a caller-controlled custom GUC as the account identity.
CREATE TABLE trader_eye.agent_principals (
    agent_id text PRIMARY KEY CHECK (length(btrim(agent_id)) BETWEEN 1 AND 100),
    database_role_name name NOT NULL UNIQUE,
    broker_name text NOT NULL CHECK (length(btrim(broker_name)) > 0),
    server_name text NOT NULL CHECK (length(btrim(server_name)) > 0),
    login_id bigint NOT NULL CHECK (login_id > 0),
    account_currency text NOT NULL CHECK (length(btrim(account_currency)) > 0),
    created_at_utc timestamptz NOT NULL DEFAULT now(),
    UNIQUE (broker_name, server_name, login_id)
);

ALTER TABLE trader_eye.agent_principals ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE trader_eye.agent_principals FROM PUBLIC, anon, authenticated, trader_eye_backend;

CREATE OR REPLACE FUNCTION trader_eye.current_agent_id()
RETURNS text
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, trader_eye
AS $$
    SELECT principal.agent_id
    FROM trader_eye.agent_principals AS principal
    WHERE principal.database_role_name = session_user::name
$$;

CREATE OR REPLACE FUNCTION trader_eye.current_agent_matches_broker_account(
    p_broker_name text,
    p_server_name text,
    p_login_id bigint,
    p_account_currency text
)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, trader_eye
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM trader_eye.agent_principals AS principal
        WHERE principal.database_role_name = session_user::name
          AND principal.broker_name = p_broker_name
          AND principal.server_name = p_server_name
          AND principal.login_id = p_login_id
          AND upper(principal.account_currency) = upper(p_account_currency)
    )
$$;

CREATE OR REPLACE FUNCTION trader_eye.current_agent_account_id()
RETURNS uuid
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, trader_eye
AS $$
    SELECT account.id
    FROM trader_eye.agent_principals AS principal
    JOIN trader_eye.broker_accounts AS account
      ON account.broker_name = principal.broker_name
     AND account.server_name = principal.server_name
     AND account.login_id = principal.login_id
     AND upper(account.account_currency) = upper(principal.account_currency)
     AND account.is_enabled
    WHERE principal.database_role_name = session_user::name
$$;

REVOKE ALL ON FUNCTION trader_eye.current_agent_id() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION trader_eye.current_agent_matches_broker_account(text, text, bigint, text)
    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION trader_eye.current_agent_account_id() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION trader_eye.current_agent_id() TO trader_eye_backend;
GRANT EXECUTE ON FUNCTION trader_eye.current_agent_matches_broker_account(text, text, bigint, text)
    TO trader_eye_backend;
GRANT EXECUTE ON FUNCTION trader_eye.current_agent_account_id() TO trader_eye_backend;

-- Remove the previous broad backend policies before installing principal-bound policies.
DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.broker_accounts;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.broker_accounts;
DROP POLICY IF EXISTS trader_eye_backend_update ON trader_eye.broker_accounts;

CREATE POLICY trader_eye_backend_select ON trader_eye.broker_accounts
    FOR SELECT TO trader_eye_backend
    USING (trader_eye.current_agent_matches_broker_account(
        broker_name, server_name, login_id, account_currency
    ));
CREATE POLICY trader_eye_backend_insert ON trader_eye.broker_accounts
    FOR INSERT TO trader_eye_backend
    WITH CHECK (trader_eye.current_agent_matches_broker_account(
        broker_name, server_name, login_id, account_currency
    ));
CREATE POLICY trader_eye_backend_update ON trader_eye.broker_accounts
    FOR UPDATE TO trader_eye_backend
    USING (trader_eye.current_agent_matches_broker_account(
        broker_name, server_name, login_id, account_currency
    ))
    WITH CHECK (trader_eye.current_agent_matches_broker_account(
        broker_name, server_name, login_id, account_currency
    ));

-- Account-bearing tables: every row is bound to the account resolved from session_user.
DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.account_snapshots;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.account_snapshots;
CREATE POLICY trader_eye_backend_select ON trader_eye.account_snapshots
    FOR SELECT TO trader_eye_backend
    USING (account_id = trader_eye.current_agent_account_id());
CREATE POLICY trader_eye_backend_insert ON trader_eye.account_snapshots
    FOR INSERT TO trader_eye_backend
    WITH CHECK (account_id = trader_eye.current_agent_account_id());

DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.symbol_specs;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.symbol_specs;
CREATE POLICY trader_eye_backend_select ON trader_eye.symbol_specs
    FOR SELECT TO trader_eye_backend
    USING (account_id = trader_eye.current_agent_account_id());
CREATE POLICY trader_eye_backend_insert ON trader_eye.symbol_specs
    FOR INSERT TO trader_eye_backend
    WITH CHECK (account_id = trader_eye.current_agent_account_id());

DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.broker_positions;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.broker_positions;
DROP POLICY IF EXISTS trader_eye_backend_update ON trader_eye.broker_positions;
CREATE POLICY trader_eye_backend_select ON trader_eye.broker_positions
    FOR SELECT TO trader_eye_backend
    USING (account_id = trader_eye.current_agent_account_id());
CREATE POLICY trader_eye_backend_insert ON trader_eye.broker_positions
    FOR INSERT TO trader_eye_backend
    WITH CHECK (account_id = trader_eye.current_agent_account_id());
CREATE POLICY trader_eye_backend_update ON trader_eye.broker_positions
    FOR UPDATE TO trader_eye_backend
    USING (account_id = trader_eye.current_agent_account_id())
    WITH CHECK (account_id = trader_eye.current_agent_account_id());

DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.broker_orders;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.broker_orders;
DROP POLICY IF EXISTS trader_eye_backend_update ON trader_eye.broker_orders;
CREATE POLICY trader_eye_backend_select ON trader_eye.broker_orders
    FOR SELECT TO trader_eye_backend
    USING (account_id = trader_eye.current_agent_account_id());
CREATE POLICY trader_eye_backend_insert ON trader_eye.broker_orders
    FOR INSERT TO trader_eye_backend
    WITH CHECK (account_id = trader_eye.current_agent_account_id());
CREATE POLICY trader_eye_backend_update ON trader_eye.broker_orders
    FOR UPDATE TO trader_eye_backend
    USING (account_id = trader_eye.current_agent_account_id())
    WITH CHECK (account_id = trader_eye.current_agent_account_id());

DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.broker_order_observations;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.broker_order_observations;
CREATE POLICY trader_eye_backend_select ON trader_eye.broker_order_observations
    FOR SELECT TO trader_eye_backend
    USING (account_id = trader_eye.current_agent_account_id());
CREATE POLICY trader_eye_backend_insert ON trader_eye.broker_order_observations
    FOR INSERT TO trader_eye_backend
    WITH CHECK (account_id = trader_eye.current_agent_account_id());

DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.broker_deals;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.broker_deals;
CREATE POLICY trader_eye_backend_select ON trader_eye.broker_deals
    FOR SELECT TO trader_eye_backend
    USING (account_id = trader_eye.current_agent_account_id());
CREATE POLICY trader_eye_backend_insert ON trader_eye.broker_deals
    FOR INSERT TO trader_eye_backend
    WITH CHECK (account_id = trader_eye.current_agent_account_id());

DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.risk_ledger_entries;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.risk_ledger_entries;
CREATE POLICY trader_eye_backend_select ON trader_eye.risk_ledger_entries
    FOR SELECT TO trader_eye_backend
    USING (account_id = trader_eye.current_agent_account_id());
CREATE POLICY trader_eye_backend_insert ON trader_eye.risk_ledger_entries
    FOR INSERT TO trader_eye_backend
    WITH CHECK (account_id = trader_eye.current_agent_account_id());

DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.agent_heartbeats;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.agent_heartbeats;
DROP POLICY IF EXISTS trader_eye_backend_update ON trader_eye.agent_heartbeats;
CREATE POLICY trader_eye_backend_select ON trader_eye.agent_heartbeats
    FOR SELECT TO trader_eye_backend
    USING (
        agent_id = trader_eye.current_agent_id()
        AND account_id = trader_eye.current_agent_account_id()
    );
CREATE POLICY trader_eye_backend_insert ON trader_eye.agent_heartbeats
    FOR INSERT TO trader_eye_backend
    WITH CHECK (
        agent_id = trader_eye.current_agent_id()
        AND account_id = trader_eye.current_agent_account_id()
    );
CREATE POLICY trader_eye_backend_update ON trader_eye.agent_heartbeats
    FOR UPDATE TO trader_eye_backend
    USING (
        agent_id = trader_eye.current_agent_id()
        AND account_id = trader_eye.current_agent_account_id()
    )
    WITH CHECK (
        agent_id = trader_eye.current_agent_id()
        AND account_id = trader_eye.current_agent_account_id()
    );

DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.market_quotes;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.market_quotes;
CREATE POLICY trader_eye_backend_select ON trader_eye.market_quotes
    FOR SELECT TO trader_eye_backend
    USING (source_id = trader_eye.current_agent_id());
CREATE POLICY trader_eye_backend_insert ON trader_eye.market_quotes
    FOR INSERT TO trader_eye_backend
    WITH CHECK (source_id = trader_eye.current_agent_id());

DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.market_bars;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.market_bars;
CREATE POLICY trader_eye_backend_select ON trader_eye.market_bars
    FOR SELECT TO trader_eye_backend
    USING (
        account_id = trader_eye.current_agent_account_id()
        AND source_id = trader_eye.current_agent_id()
    );
CREATE POLICY trader_eye_backend_insert ON trader_eye.market_bars
    FOR INSERT TO trader_eye_backend
    WITH CHECK (
        account_id = trader_eye.current_agent_account_id()
        AND source_id = trader_eye.current_agent_id()
    );

-- This table was created after the original ingestion policy set.
DROP POLICY IF EXISTS trader_eye_backend_select ON trader_eye.account_risk_states;
DROP POLICY IF EXISTS trader_eye_backend_insert ON trader_eye.account_risk_states;
CREATE POLICY trader_eye_backend_select ON trader_eye.account_risk_states
    FOR SELECT TO trader_eye_backend
    USING (
        account_id = trader_eye.current_agent_account_id()
        AND source_agent_id = trader_eye.current_agent_id()
    );
CREATE POLICY trader_eye_backend_insert ON trader_eye.account_risk_states
    FOR INSERT TO trader_eye_backend
    WITH CHECK (
        account_id = trader_eye.current_agent_account_id()
        AND source_agent_id = trader_eye.current_agent_id()
    );

-- A shared runtime login cannot be safely mapped to multiple agents.
-- Keep the legacy template non-login; provision one dedicated login per agent.
REVOKE trader_eye_backend FROM trader_eye_runtime;
ALTER ROLE trader_eye_runtime NOLOGIN;
