create index if not exists agent_heartbeats_account_idx on trader_eye.agent_heartbeats(account_id);
create index if not exists analysis_runs_account_time_idx on trader_eye.analysis_runs(account_id,created_at_utc desc);
