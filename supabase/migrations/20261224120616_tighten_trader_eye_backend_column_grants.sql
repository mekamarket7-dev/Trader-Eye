-- Reduce the backend role from table-wide UPDATE to the exact columns used by ingestion.
REVOKE UPDATE ON
    trader_eye.broker_accounts,
    trader_eye.broker_positions,
    trader_eye.broker_orders,
    trader_eye.agent_heartbeats
FROM trader_eye_backend;

GRANT UPDATE (last_seen_at_utc, account_kind)
    ON trader_eye.broker_accounts TO trader_eye_backend;

GRANT UPDATE (is_open)
    ON trader_eye.broker_positions TO trader_eye_backend;

GRANT UPDATE (
    symbol, order_type, order_state, volume_initial, volume_current,
    price_open, stop_loss, take_profit, setup_at_utc, done_at_utc,
    observed_at_utc, raw_payload
) ON trader_eye.broker_orders TO trader_eye_backend;

GRANT UPDATE (
    account_id, agent_version, operating_mode, system_state,
    last_seen_at_utc, payload
) ON trader_eye.agent_heartbeats TO trader_eye_backend;
