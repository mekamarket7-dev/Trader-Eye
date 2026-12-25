-- Exercise PostgreSQL RLS with two independent database identities.
-- Run only against the disposable CI database as its superuser.
CREATE ROLE trader_eye_agent_a NOLOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE ROLE trader_eye_agent_b NOLOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE ROLE trader_eye_agent_unmapped NOLOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;

GRANT trader_eye_backend TO trader_eye_agent_a WITH INHERIT TRUE, SET FALSE;
GRANT trader_eye_backend TO trader_eye_agent_b WITH INHERIT TRUE, SET FALSE;
GRANT trader_eye_backend TO trader_eye_agent_unmapped WITH INHERIT TRUE, SET FALSE;

INSERT INTO trader_eye.broker_accounts
    (id, broker_name, server_name, login_id, account_currency, account_kind)
VALUES
    ('00000000-0000-0000-0000-0000000000a1', 'MetaTrader 5', 'Demo-A', 10001, 'USD', 'DEMO'),
    ('00000000-0000-0000-0000-0000000000b2', 'MetaTrader 5', 'Demo-B', 20002, 'EUR', 'DEMO');

INSERT INTO trader_eye.agent_principals
    (agent_id, database_role_name, broker_name, server_name, login_id, account_currency)
VALUES
    ('agent-a', 'trader_eye_agent_a', 'MetaTrader 5', 'Demo-A', 10001, 'USD'),
    ('agent-b', 'trader_eye_agent_b', 'MetaTrader 5', 'Demo-B', 20002, 'EUR');

INSERT INTO trader_eye.account_snapshots
    (account_id, captured_at_utc, balance, equity, margin, margin_free, leverage)
VALUES
    ('00000000-0000-0000-0000-0000000000a1', now(), 1000, 1000, 0, 1000, 100),
    ('00000000-0000-0000-0000-0000000000b2', now(), 2000, 2000, 0, 2000, 100);

INSERT INTO trader_eye.broker_positions
    (account_id, ticket, symbol, side, volume, price_open, profit, opened_at_utc, observed_at_utc)
VALUES
    ('00000000-0000-0000-0000-0000000000a1', 11, 'EURUSD', 'BUY', 0.1, 1.1, 0, now(), now()),
    ('00000000-0000-0000-0000-0000000000b2', 22, 'EURUSD', 'BUY', 0.1, 1.1, 0, now(), now());

SET SESSION AUTHORIZATION trader_eye_agent_a;
DO $$
DECLARE
    visible_accounts integer;
    visible_foreign_snapshots integer;
    changed_rows integer;
    blocked boolean := false;
BEGIN
    IF trader_eye.current_agent_id() IS DISTINCT FROM 'agent-a' THEN
        RAISE EXCEPTION 'database principal did not resolve to agent-a';
    END IF;

    SELECT count(*) INTO visible_accounts FROM trader_eye.broker_accounts;
    IF visible_accounts <> 1 THEN
        RAISE EXCEPTION 'agent-a must see exactly its own broker account, saw %', visible_accounts;
    END IF;

    SELECT count(*) INTO visible_foreign_snapshots
    FROM trader_eye.account_snapshots
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    IF visible_foreign_snapshots <> 0 THEN
        RAISE EXCEPTION 'agent-a can read agent-b account snapshots';
    END IF;

    PERFORM set_config('trader_eye.account_id', '00000000-0000-0000-0000-0000000000b2', true);
    SELECT count(*) INTO visible_accounts FROM trader_eye.broker_accounts;
    IF visible_accounts <> 1 THEN
        RAISE EXCEPTION 'a caller-controlled GUC changed the database account identity';
    END IF;

    BEGIN
        INSERT INTO trader_eye.account_snapshots
            (account_id, captured_at_utc, balance, equity, margin, margin_free, leverage)
        VALUES
            ('00000000-0000-0000-0000-0000000000b2', now(), 1, 1, 0, 1, 100);
    EXCEPTION WHEN insufficient_privilege THEN
        blocked := true;
    END;
    IF NOT blocked THEN
        RAISE EXCEPTION 'agent-a inserted an account-b snapshot';
    END IF;

    UPDATE trader_eye.broker_positions
    SET is_open = false
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    GET DIAGNOSTICS changed_rows = ROW_COUNT;
    IF changed_rows <> 0 THEN
        RAISE EXCEPTION 'agent-a updated agent-b positions';
    END IF;

    UPDATE trader_eye.broker_positions
    SET is_open = false
    WHERE account_id = '00000000-0000-0000-0000-0000000000a1';
    GET DIAGNOSTICS changed_rows = ROW_COUNT;
    IF changed_rows <> 1 THEN
        RAISE EXCEPTION 'agent-a could not update its own position';
    END IF;

    blocked := false;
    BEGIN
        EXECUTE 'SET ROLE trader_eye_backend';
    EXCEPTION WHEN insufficient_privilege THEN
        blocked := true;
    END;
    IF NOT blocked THEN
        RAISE EXCEPTION 'agent-a was able to SET ROLE trader_eye_backend';
    END IF;
END;
$$;
RESET SESSION AUTHORIZATION;

SET SESSION AUTHORIZATION trader_eye_agent_b;
DO $$
DECLARE
    visible_accounts integer;
BEGIN
    IF trader_eye.current_agent_id() IS DISTINCT FROM 'agent-b' THEN
        RAISE EXCEPTION 'database principal did not resolve to agent-b';
    END IF;
    SELECT count(*) INTO visible_accounts FROM trader_eye.broker_accounts;
    IF visible_accounts <> 1 THEN
        RAISE EXCEPTION 'agent-b must see exactly its own broker account, saw %', visible_accounts;
    END IF;
END;
$$;
RESET SESSION AUTHORIZATION;

SET SESSION AUTHORIZATION trader_eye_agent_unmapped;
DO $$
DECLARE
    visible_accounts integer;
    blocked boolean := false;
BEGIN
    IF trader_eye.current_agent_id() IS NOT NULL THEN
        RAISE EXCEPTION 'unmapped database login resolved to an agent';
    END IF;
    SELECT count(*) INTO visible_accounts FROM trader_eye.broker_accounts;
    IF visible_accounts <> 0 THEN
        RAISE EXCEPTION 'unmapped database login can read broker accounts';
    END IF;
    BEGIN
        INSERT INTO trader_eye.broker_accounts
            (broker_name, server_name, login_id, account_currency, account_kind)
        VALUES ('MetaTrader 5', 'Demo-X', 30003, 'USD', 'DEMO');
    EXCEPTION WHEN insufficient_privilege THEN
        blocked := true;
    END;
    IF NOT blocked THEN
        RAISE EXCEPTION 'unmapped database login created a broker account';
    END IF;
END;
$$;
RESET SESSION AUTHORIZATION;

DO $$
BEGIN
    RAISE NOTICE 'Database principal account isolation tests passed for agent-a, agent-b and unmapped principal';
END;
$$;
