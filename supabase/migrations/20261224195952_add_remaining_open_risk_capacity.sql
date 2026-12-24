ALTER TABLE trader_eye.account_risk_states
  ADD COLUMN remaining_open_risk_capacity numeric;

ALTER TABLE trader_eye.account_risk_states
  ADD CONSTRAINT account_risk_states_remaining_open_risk_capacity_nonnegative
  CHECK (
    remaining_open_risk_capacity IS NULL
    OR remaining_open_risk_capacity >= 0
  );

COMMENT ON COLUMN trader_eye.account_risk_states.remaining_open_risk_capacity IS
  'Cash-denominated headroom under the signed total-open-risk fraction after reserving all open-position stop risk.';
