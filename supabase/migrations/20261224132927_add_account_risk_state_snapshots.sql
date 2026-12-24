CREATE TABLE trader_eye.account_risk_states (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES trader_eye.broker_accounts(id),
    calculated_at_utc timestamptz NOT NULL,
    policy_id text NOT NULL CHECK (length(btrim(policy_id)) > 0),
    policy_version bigint NOT NULL CHECK (policy_version > 0),
    status text NOT NULL CHECK (status IN ('READY', 'SAFE_HOLD')),
    reason_codes text[] NOT NULL DEFAULT '{}',
    account_currency text NOT NULL CHECK (length(btrim(account_currency)) > 0),
    equity numeric NOT NULL,
    margin_utilization_fraction numeric NOT NULL CHECK (margin_utilization_fraction >= 0),
    daily_net_pnl numeric,
    daily_loss_amount numeric CHECK (daily_loss_amount IS NULL OR daily_loss_amount >= 0),
    daily_loss_fraction numeric CHECK (daily_loss_fraction IS NULL OR daily_loss_fraction >= 0),
    drawdown_amount numeric CHECK (drawdown_amount IS NULL OR drawdown_amount >= 0),
    drawdown_fraction numeric CHECK (drawdown_fraction IS NULL OR drawdown_fraction >= 0),
    open_position_risk numeric CHECK (open_position_risk IS NULL OR open_position_risk >= 0),
    remaining_daily_risk_capacity numeric CHECK (
        remaining_daily_risk_capacity IS NULL OR remaining_daily_risk_capacity >= 0
    ),
    new_trade_risk_budget numeric NOT NULL CHECK (new_trade_risk_budget >= 0),
    open_positions integer NOT NULL CHECK (open_positions >= 0),
    source_agent_id text NOT NULL CHECK (length(btrim(source_agent_id)) > 0),
    evidence_hash char(64) NOT NULL CHECK (evidence_hash ~ '^[0-9a-f]{64}$'),
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at_utc timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT account_risk_states_account_time_key UNIQUE (account_id, calculated_at_utc),
    CONSTRAINT account_risk_states_safe_hold_budget_check
        CHECK (status <> 'SAFE_HOLD' OR new_trade_risk_budget = 0)
);

CREATE INDEX idx_account_risk_states_account_policy
    ON trader_eye.account_risk_states (account_id, policy_id, policy_version);

ALTER TABLE trader_eye.account_risk_states ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE trader_eye.account_risk_states FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON TABLE trader_eye.account_risk_states TO trader_eye_backend;
GRANT USAGE, SELECT ON SEQUENCE trader_eye.account_risk_states_id_seq TO trader_eye_backend;

CREATE POLICY trader_eye_backend_select
    ON trader_eye.account_risk_states
    FOR SELECT TO trader_eye_backend
    USING (true);

CREATE POLICY trader_eye_backend_insert
    ON trader_eye.account_risk_states
    FOR INSERT TO trader_eye_backend
    WITH CHECK (true);
