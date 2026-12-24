ALTER TABLE trader_eye.broker_positions
    ADD COLUMN position_identifier bigint;

ALTER TABLE trader_eye.broker_positions
    ADD CONSTRAINT broker_positions_position_identifier_positive
    CHECK (position_identifier IS NULL OR position_identifier > 0);

CREATE INDEX broker_positions_account_position_identifier_observed_idx
    ON trader_eye.broker_positions
       (account_id, position_identifier, observed_at_utc DESC)
    WHERE position_identifier IS NOT NULL;
