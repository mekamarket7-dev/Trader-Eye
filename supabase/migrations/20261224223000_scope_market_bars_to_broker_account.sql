-- Scope OHLC bars to the broker account authenticated by the agent.
-- Existing rows are retained; rows without an unambiguous historical agent/account
-- mapping remain NULL and are not silently assigned to an account.
ALTER TABLE trader_eye.market_bars
    ADD COLUMN account_id uuid
    REFERENCES trader_eye.broker_accounts(id);

UPDATE trader_eye.market_bars AS bars
SET account_id = heartbeats.account_id
FROM trader_eye.agent_heartbeats AS heartbeats
WHERE bars.account_id IS NULL
  AND bars.source_id = heartbeats.agent_id
  AND heartbeats.account_id IS NOT NULL;

CREATE INDEX market_bars_account_series_idx
    ON trader_eye.market_bars(account_id, symbol, timeframe, open_time_utc DESC)
    WHERE account_id IS NOT NULL;

CREATE UNIQUE INDEX market_bars_account_source_bar_uidx
    ON trader_eye.market_bars(account_id, source_id, symbol, timeframe, open_time_utc)
    WHERE account_id IS NOT NULL;

GRANT SELECT, INSERT ON trader_eye.market_bars TO trader_eye_backend;

CREATE POLICY trader_eye_backend_select
    ON trader_eye.market_bars
    FOR SELECT TO trader_eye_backend
    USING (account_id IS NOT NULL);

CREATE POLICY trader_eye_backend_insert
    ON trader_eye.market_bars
    FOR INSERT TO trader_eye_backend
    WITH CHECK (account_id IS NOT NULL);
