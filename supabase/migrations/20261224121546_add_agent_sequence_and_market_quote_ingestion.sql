ALTER TABLE trader_eye.agent_heartbeats
    ADD COLUMN last_request_sequence bigint NOT NULL DEFAULT 0
    CHECK (last_request_sequence >= 0);

GRANT UPDATE (last_request_sequence)
    ON trader_eye.agent_heartbeats TO trader_eye_backend;

GRANT SELECT, INSERT ON trader_eye.market_quotes TO trader_eye_backend;

CREATE POLICY trader_eye_backend_select
    ON trader_eye.market_quotes FOR SELECT TO trader_eye_backend USING (true);

CREATE POLICY trader_eye_backend_insert
    ON trader_eye.market_quotes FOR INSERT TO trader_eye_backend WITH CHECK (true);
