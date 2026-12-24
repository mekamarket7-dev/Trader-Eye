ALTER TABLE trader_eye.account_risk_states
    ADD COLUMN remaining_drawdown_capacity numeric
    CHECK (
        remaining_drawdown_capacity IS NULL
        OR remaining_drawdown_capacity >= 0
    );

ALTER TABLE trader_eye.account_risk_states
    ADD CONSTRAINT account_risk_states_ready_drawdown_capacity_check
    CHECK (
        status <> 'READY'
        OR remaining_drawdown_capacity IS NOT NULL
    );
