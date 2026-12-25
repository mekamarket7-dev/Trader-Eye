DO $$
DECLARE
    table_total integer;
    rls_total integer;
    policy_total integer;
BEGIN
    SELECT count(*) INTO table_total
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'trader_eye' AND c.relkind = 'r';

    SELECT count(*) INTO rls_total
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'trader_eye' AND c.relkind = 'r' AND c.relrowsecurity;

    SELECT count(*) INTO policy_total
    FROM pg_policies
    WHERE schemaname = 'trader_eye';

    IF table_total <> 17 THEN
        RAISE EXCEPTION 'expected 17 trader_eye tables, found %', table_total;
    END IF;
    IF rls_total <> table_total THEN
        RAISE EXCEPTION 'RLS is not enabled on every table (% of %)', rls_total, table_total;
    END IF;
    IF policy_total <> 28 THEN
        RAISE EXCEPTION 'expected 28 baseline RLS policies, found %', policy_total;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'trader_eye'
          AND tablename IN (
              'broker_accounts', 'account_snapshots', 'symbol_specs',
              'broker_positions', 'broker_orders', 'broker_order_observations',
              'broker_deals', 'risk_ledger_entries', 'agent_heartbeats',
              'market_quotes', 'market_bars', 'account_risk_states'
          )
          AND (
              lower(trim(both '() ' from coalesce(qual, ''))) = 'true'
              OR lower(trim(both '() ' from coalesce(with_check, ''))) = 'true'
          )
    ) THEN
        RAISE EXCEPTION 'an account-bearing backend RLS policy is still unscoped';
    END IF;

    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'trader_eye.agent_principals'::regclass) THEN
        RAISE EXCEPTION 'agent_principals must have RLS enabled';
    END IF;
    IF has_table_privilege('trader_eye_backend', 'trader_eye.agent_principals', 'SELECT')
       OR has_table_privilege('trader_eye_backend', 'trader_eye.agent_principals', 'INSERT')
       OR has_table_privilege('trader_eye_backend', 'trader_eye.agent_principals', 'UPDATE')
       OR has_table_privilege('trader_eye_backend', 'trader_eye.agent_principals', 'DELETE') THEN
        RAISE EXCEPTION 'backend must not access the agent principal mapping table directly';
    END IF;

    IF NOT has_function_privilege(
        'trader_eye_backend', 'trader_eye.current_agent_id()', 'EXECUTE'
    ) OR has_function_privilege(
        'anon', 'trader_eye.current_agent_id()', 'EXECUTE'
    ) OR has_function_privilege(
        'authenticated', 'trader_eye.current_agent_id()', 'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'agent identity helper function grants are incorrect';
    END IF;

    IF NOT (
        SELECT prosecdef
        FROM pg_proc
        WHERE oid = 'trader_eye.current_agent_id()'::regprocedure
    ) THEN
        RAISE EXCEPTION 'agent identity helper must be SECURITY DEFINER';
    END IF;

    IF has_schema_privilege('anon', 'trader_eye', 'USAGE')
       OR has_schema_privilege('authenticated', 'trader_eye', 'USAGE') THEN
        RAISE EXCEPTION 'Data API roles must not have trader_eye schema usage';
    END IF;

    IF (SELECT rolsuper OR rolbypassrls OR rolcanlogin OR rolcreatedb OR rolcreaterole
        FROM pg_roles WHERE rolname = 'trader_eye_backend') THEN
        RAISE EXCEPTION 'trader_eye_backend role attributes are too permissive';
    END IF;

    IF has_table_privilege('trader_eye_backend', 'trader_eye.broker_orders', 'DELETE')
       OR has_table_privilege('trader_eye_backend', 'trader_eye.execution_intents', 'SELECT')
       OR has_table_privilege('trader_eye_backend', 'trader_eye.execution_intents', 'INSERT')
       OR has_table_privilege('trader_eye_backend', 'trader_eye.execution_events', 'SELECT')
       OR has_table_privilege('trader_eye_backend', 'trader_eye.system_events', 'INSERT') THEN
        RAISE EXCEPTION 'backend has an unexpected table privilege';
    END IF;

    IF NOT has_column_privilege(
        'trader_eye_backend', 'trader_eye.agent_heartbeats', 'last_request_sequence', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'backend is missing the request-sequence column update grant';
    END IF;

    IF has_column_privilege(
        'trader_eye_backend', 'trader_eye.agent_heartbeats', 'agent_id', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'backend must not be able to update the agent primary identity';
    END IF;

    IF pg_has_role('trader_eye_runtime', 'trader_eye_backend', 'MEMBER')
       OR (SELECT rolcanlogin FROM pg_roles WHERE rolname = 'trader_eye_runtime') THEN
        RAISE EXCEPTION 'legacy shared runtime role must remain NOLOGIN and outside the backend group';
    END IF;

    RAISE NOTICE 'Trader Eye empty-database migration verification passed: % tables, % RLS policies',
        table_total, policy_total;
END;
$$;
