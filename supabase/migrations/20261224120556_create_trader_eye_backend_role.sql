-- Private, least-privilege role for the trusted Cloud Core PostgreSQL adapter.
-- A separate LOGIN role is provisioned by the operator and granted membership.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trader_eye_backend') THEN
        CREATE ROLE trader_eye_backend
            NOLOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
END
$$;

REVOKE ALL ON SCHEMA trader_eye FROM trader_eye_backend;
GRANT USAGE ON SCHEMA trader_eye TO trader_eye_backend;

REVOKE ALL ON TABLE
    trader_eye.broker_accounts,
    trader_eye.account_snapshots,
    trader_eye.symbol_specs,
    trader_eye.broker_positions,
    trader_eye.broker_orders,
    trader_eye.broker_order_observations,
    trader_eye.broker_deals,
    trader_eye.risk_ledger_entries,
    trader_eye.agent_heartbeats
FROM trader_eye_backend;

GRANT SELECT, INSERT, UPDATE ON
    trader_eye.broker_accounts,
    trader_eye.broker_positions,
    trader_eye.broker_orders,
    trader_eye.agent_heartbeats
TO trader_eye_backend;

GRANT SELECT, INSERT ON
    trader_eye.account_snapshots,
    trader_eye.symbol_specs,
    trader_eye.broker_order_observations,
    trader_eye.broker_deals,
    trader_eye.risk_ledger_entries
TO trader_eye_backend;

GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA trader_eye TO trader_eye_backend;
