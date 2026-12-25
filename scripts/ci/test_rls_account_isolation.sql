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

INSERT INTO trader_eye.symbol_specs
    (account_id, symbol, digits, point_size, tick_size, tick_value, contract_size,
     volume_min, volume_max, volume_step, trade_mode, observed_at_utc)
VALUES
    ('00000000-0000-0000-0000-0000000000a1', 'EURUSD', 5, 0.00001, 0.00001, 1, 100000, 0.01, 100, 0.01, 4, now()),
    ('00000000-0000-0000-0000-0000000000b2', 'EURUSD', 5, 0.00001, 0.00001, 1, 100000, 0.01, 100, 0.01, 4, now());

INSERT INTO trader_eye.broker_orders
    (account_id, ticket, symbol, order_type, order_state, volume_initial,
     volume_current, price_open, setup_at_utc, observed_at_utc)
VALUES
    ('00000000-0000-0000-0000-0000000000a1', 111, 'EURUSD', 'BUY', 'ACTIVE', 0.1, 0.1, 1.1, now(), now()),
    ('00000000-0000-0000-0000-0000000000b2', 222, 'EURUSD', 'BUY', 'ACTIVE', 0.1, 0.1, 1.1, now(), now());

INSERT INTO trader_eye.broker_order_observations
    (account_id, ticket, observed_at_utc, order_state, volume_current)
VALUES
    ('00000000-0000-0000-0000-0000000000a1', 111, now(), 'ACTIVE', 0.1),
    ('00000000-0000-0000-0000-0000000000b2', 222, now(), 'ACTIVE', 0.1);

INSERT INTO trader_eye.broker_deals
    (account_id, deal_ticket, symbol, deal_type, entry_type, volume, price, occurred_at_utc)
VALUES
    ('00000000-0000-0000-0000-0000000000a1', 1111, 'EURUSD', '0', '0', 0.1, 1.1, now()),
    ('00000000-0000-0000-0000-0000000000b2', 2222, 'EURUSD', '0', '0', 0.1, 1.1, now());

INSERT INTO trader_eye.risk_ledger_entries
    (account_id, idempotency_key, event_type, amount, currency, occurred_at_utc)
VALUES
    ('00000000-0000-0000-0000-0000000000a1', 'ci-a', 'TRADING', 1, 'USD', now()),
    ('00000000-0000-0000-0000-0000000000b2', 'ci-b', 'TRADING', 1, 'EUR', now());

INSERT INTO trader_eye.account_risk_states
    (account_id, calculated_at_utc, policy_id, policy_version, status, reason_codes,
     account_currency, equity, margin_utilization_fraction, new_trade_risk_budget,
     open_positions, source_agent_id, evidence_hash)
VALUES
    ('00000000-0000-0000-0000-0000000000a1', now(), 'ci-policy', 1, 'SAFE_HOLD',
     ARRAY['CI'], 'USD', 1000, 0, 0, 0, 'agent-a', repeat('a', 64)),
    ('00000000-0000-0000-0000-0000000000b2', now(), 'ci-policy', 1, 'SAFE_HOLD',
     ARRAY['CI'], 'EUR', 2000, 0, 0, 0, 'agent-b', repeat('b', 64));

INSERT INTO trader_eye.agent_heartbeats
    (agent_id, account_id, agent_version, operating_mode, system_state, last_seen_at_utc)
VALUES
    ('agent-a', '00000000-0000-0000-0000-0000000000a1', 'ci', 'READ_ONLY', 'TEST', now()),
    ('agent-b', '00000000-0000-0000-0000-0000000000b2', 'ci', 'READ_ONLY', 'TEST', now());

INSERT INTO trader_eye.market_quotes
    (source_id, symbol, bid, ask, source_time_utc, captured_at_utc)
VALUES
    ('agent-a', 'EURUSD', 1.1, 1.1001, now(), now()),
    ('agent-b', 'EURUSD', 1.2, 1.2001, now(), now());

INSERT INTO trader_eye.market_bars
    (account_id, source_id, symbol, timeframe, open_time_utc,
     open, high, low, close, is_complete, captured_at_utc)
VALUES
    ('00000000-0000-0000-0000-0000000000a1', 'agent-a', 'EURUSD', 'M5', now(), 1.1, 1.2, 1.0, 1.15, true, now()),
    ('00000000-0000-0000-0000-0000000000b2', 'agent-b', 'EURUSD', 'M5', now(), 1.2, 1.3, 1.1, 1.25, true, now());

SET SESSION AUTHORIZATION trader_eye_agent_a;
DO $agent_a$
DECLARE
    visible_accounts integer;
    visible_foreign_snapshots integer;
    changed_rows integer;
    blocked boolean := false;
    statement text;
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

    SELECT count(*) INTO visible_foreign_snapshots FROM trader_eye.symbol_specs
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    IF visible_foreign_snapshots <> 0 THEN RAISE EXCEPTION 'agent-a can read agent-b symbol specs'; END IF;
    SELECT count(*) INTO visible_foreign_snapshots FROM trader_eye.broker_positions
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    IF visible_foreign_snapshots <> 0 THEN RAISE EXCEPTION 'agent-a can read agent-b positions'; END IF;
    SELECT count(*) INTO visible_foreign_snapshots FROM trader_eye.broker_orders
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    IF visible_foreign_snapshots <> 0 THEN RAISE EXCEPTION 'agent-a can read agent-b orders'; END IF;
    SELECT count(*) INTO visible_foreign_snapshots FROM trader_eye.broker_order_observations
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    IF visible_foreign_snapshots <> 0 THEN RAISE EXCEPTION 'agent-a can read agent-b order observations'; END IF;
    SELECT count(*) INTO visible_foreign_snapshots FROM trader_eye.broker_deals
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    IF visible_foreign_snapshots <> 0 THEN RAISE EXCEPTION 'agent-a can read agent-b deals'; END IF;
    SELECT count(*) INTO visible_foreign_snapshots FROM trader_eye.risk_ledger_entries
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    IF visible_foreign_snapshots <> 0 THEN RAISE EXCEPTION 'agent-a can read agent-b risk ledger'; END IF;
    SELECT count(*) INTO visible_foreign_snapshots FROM trader_eye.account_risk_states
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    IF visible_foreign_snapshots <> 0 THEN RAISE EXCEPTION 'agent-a can read agent-b risk states'; END IF;
    SELECT count(*) INTO visible_foreign_snapshots FROM trader_eye.agent_heartbeats
    WHERE agent_id = 'agent-b';
    IF visible_foreign_snapshots <> 0 THEN RAISE EXCEPTION 'agent-a can read agent-b heartbeat'; END IF;
    SELECT count(*) INTO visible_foreign_snapshots FROM trader_eye.market_quotes
    WHERE source_id = 'agent-b';
    IF visible_foreign_snapshots <> 0 THEN RAISE EXCEPTION 'agent-a can read agent-b quotes'; END IF;
    SELECT count(*) INTO visible_foreign_snapshots FROM trader_eye.market_bars
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    IF visible_foreign_snapshots <> 0 THEN RAISE EXCEPTION 'agent-a can read agent-b market bars'; END IF;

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

    FOREACH statement IN ARRAY ARRAY[
        $q$INSERT INTO trader_eye.symbol_specs
          (account_id,symbol,digits,point_size,tick_size,tick_value,contract_size,
           volume_min,volume_max,volume_step,trade_mode,observed_at_utc)
          VALUES ('00000000-0000-0000-0000-0000000000b2','GBPUSD',5,0.00001,0.00001,1,100000,0.01,100,0.01,4,now())$q$,
        $q$INSERT INTO trader_eye.broker_positions
          (account_id,ticket,symbol,side,volume,price_open,profit,opened_at_utc,observed_at_utc)
          VALUES ('00000000-0000-0000-0000-0000000000b2',99,'GBPUSD','BUY',0.1,1.2,0,now(),now())$q$,
        $q$INSERT INTO trader_eye.broker_orders
          (account_id,ticket,symbol,order_type,order_state,volume_initial,volume_current,price_open,setup_at_utc,observed_at_utc)
          VALUES ('00000000-0000-0000-0000-0000000000b2',99,'GBPUSD','BUY','ACTIVE',0.1,0.1,1.2,now(),now())$q$,
        $q$INSERT INTO trader_eye.broker_order_observations
          (account_id,ticket,observed_at_utc,order_state,volume_current)
          VALUES ('00000000-0000-0000-0000-0000000000b2',99,now(),'ACTIVE',0.1)$q$,
        $q$INSERT INTO trader_eye.broker_deals
          (account_id,deal_ticket,symbol,deal_type,entry_type,volume,price,occurred_at_utc)
          VALUES ('00000000-0000-0000-0000-0000000000b2',999,'GBPUSD','0','0',0.1,1.2,now())$q$,
        $q$INSERT INTO trader_eye.risk_ledger_entries
          (account_id,idempotency_key,event_type,amount,currency,occurred_at_utc)
          VALUES ('00000000-0000-0000-0000-0000000000b2','cross-a','TRADING',1,'EUR',now())$q$,
        $q$INSERT INTO trader_eye.account_risk_states
          (account_id,calculated_at_utc,policy_id,policy_version,status,reason_codes,
           account_currency,equity,margin_utilization_fraction,new_trade_risk_budget,
           open_positions,source_agent_id,evidence_hash)
          VALUES ('00000000-0000-0000-0000-0000000000b2',now(),'ci-policy',1,'SAFE_HOLD',
                  ARRAY['CI'],'EUR',2000,0,0,0,'agent-a',repeat('c',64))$q$,
        $q$INSERT INTO trader_eye.account_risk_states
          (account_id,calculated_at_utc,policy_id,policy_version,status,reason_codes,
           account_currency,equity,margin_utilization_fraction,new_trade_risk_budget,
           open_positions,source_agent_id,evidence_hash)
          VALUES ('00000000-0000-0000-0000-0000000000a1',now(),'ci-policy',1,'SAFE_HOLD',
                  ARRAY['CI'],'USD',1000,0,0,0,'agent-b',repeat('d',64))$q$,
        $q$INSERT INTO trader_eye.agent_heartbeats
          (agent_id,account_id,agent_version,operating_mode,system_state,last_seen_at_utc)
          VALUES ('agent-b','00000000-0000-0000-0000-0000000000b2','ci','READ_ONLY','TEST',now())$q$,
        $q$INSERT INTO trader_eye.market_quotes
          (source_id,symbol,bid,ask,source_time_utc,captured_at_utc)
          VALUES ('agent-b','GBPUSD',1.2,1.2001,now(),now())$q$,
        $q$INSERT INTO trader_eye.market_bars
          (account_id,source_id,symbol,timeframe,open_time_utc,open,high,low,close,is_complete,captured_at_utc)
          VALUES ('00000000-0000-0000-0000-0000000000b2','agent-a','GBPUSD','M5',now(),1.2,1.3,1.1,1.25,true,now())$q$,
        $q$INSERT INTO trader_eye.broker_accounts
          (broker_name,server_name,login_id,account_currency,account_kind)
          VALUES ('MetaTrader 5','Demo-B',20002,'EUR','DEMO')$q$
    ]
    LOOP
        blocked := false;
        BEGIN
            EXECUTE statement;
        EXCEPTION WHEN insufficient_privilege THEN
            blocked := true;
        END;
        IF NOT blocked THEN
            RAISE EXCEPTION 'agent-a executed a cross-account INSERT: %', statement;
        END IF;
    END LOOP;

    UPDATE trader_eye.broker_positions
    SET is_open = false
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    GET DIAGNOSTICS changed_rows = ROW_COUNT;
    IF changed_rows <> 0 THEN
        RAISE EXCEPTION 'agent-a updated agent-b positions';
    END IF;

    UPDATE trader_eye.broker_orders
    SET order_state = 'CANCELLED'
    WHERE account_id = '00000000-0000-0000-0000-0000000000b2';
    GET DIAGNOSTICS changed_rows = ROW_COUNT;
    IF changed_rows <> 0 THEN
        RAISE EXCEPTION 'agent-a updated agent-b orders';
    END IF;

    UPDATE trader_eye.agent_heartbeats
    SET system_state = 'COMPROMISED'
    WHERE agent_id = 'agent-b';
    GET DIAGNOSTICS changed_rows = ROW_COUNT;
    IF changed_rows <> 0 THEN
        RAISE EXCEPTION 'agent-a updated agent-b heartbeat';
    END IF;

    UPDATE trader_eye.broker_accounts
    SET last_seen_at_utc = now()
    WHERE login_id = 20002;
    GET DIAGNOSTICS changed_rows = ROW_COUNT;
    IF changed_rows <> 0 THEN
        RAISE EXCEPTION 'agent-a updated agent-b broker account';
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
$agent_a$;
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
