create schema if not exists trader_eye;
revoke all on schema trader_eye from public, anon, authenticated;
grant usage on schema trader_eye to service_role;

create table trader_eye.broker_accounts (
 id uuid primary key default gen_random_uuid(),
 broker_name text not null, server_name text not null,
 login_id bigint not null check (login_id > 0),
 account_currency text not null check (length(trim(account_currency)) > 0),
 account_kind text not null default 'UNKNOWN' check (account_kind in ('DEMO','LIVE','UNKNOWN')),
 is_enabled boolean not null default true,
 first_seen_at_utc timestamptz not null default now(),
 last_seen_at_utc timestamptz not null default now(),
 metadata jsonb not null default '{}'::jsonb,
 unique (broker_name, server_name, login_id)
);

create table trader_eye.account_snapshots (
 id bigint generated always as identity primary key,
 account_id uuid not null references trader_eye.broker_accounts(id),
 captured_at_utc timestamptz not null,
 balance numeric(30,10) not null, equity numeric(30,10) not null,
 margin numeric(30,10) not null, margin_free numeric(30,10) not null,
 leverage integer not null check (leverage > 0),
 source text not null default 'MT5', raw_payload jsonb not null default '{}'::jsonb,
 unique (account_id,captured_at_utc)
);
create index account_snapshots_account_time_idx on trader_eye.account_snapshots(account_id,captured_at_utc desc);

create table trader_eye.symbol_specs (
 id bigint generated always as identity primary key,
 account_id uuid not null references trader_eye.broker_accounts(id),
 symbol text not null, digits integer not null check (digits >= 0),
 point_size numeric(30,12) not null check (point_size > 0),
 tick_size numeric(30,12) not null check (tick_size > 0),
 tick_value numeric(30,12) not null check (tick_value >= 0),
 contract_size numeric(30,12) not null check (contract_size >= 0),
 volume_min numeric(30,12) not null check (volume_min > 0),
 volume_max numeric(30,12) not null check (volume_max >= volume_min),
 volume_step numeric(30,12) not null check (volume_step > 0),
 trade_mode integer not null, observed_at_utc timestamptz not null,
 raw_payload jsonb not null default '{}'::jsonb,
 unique (account_id,symbol,observed_at_utc)
);
create index symbol_specs_lookup_idx on trader_eye.symbol_specs(account_id,symbol,observed_at_utc desc);

create table trader_eye.market_quotes (
 id bigint generated always as identity primary key,
 source_id text not null, symbol text not null,
 bid numeric(30,12) not null check (bid > 0),
 ask numeric(30,12) not null check (ask >= bid),
 source_time_utc timestamptz not null, captured_at_utc timestamptz not null,
 source_time_msc bigint,
 unique (source_id,symbol,source_time_utc)
);
create index market_quotes_symbol_time_idx on trader_eye.market_quotes(symbol,source_time_utc desc);

create table trader_eye.market_bars (
 id bigint generated always as identity primary key,
 source_id text not null, symbol text not null, timeframe text not null,
 open_time_utc timestamptz not null,
 open numeric(30,12) not null check (open > 0),
 high numeric(30,12) not null check (high > 0),
 low numeric(30,12) not null check (low > 0),
 close numeric(30,12) not null check (close > 0),
 tick_volume bigint not null default 0 check (tick_volume >= 0),
 spread integer not null default 0 check (spread >= 0),
 real_volume numeric(30,8) not null default 0 check (real_volume >= 0),
 is_complete boolean not null default false,
 captured_at_utc timestamptz not null default now(),
 check (high >= greatest(open,close,low)),
 check (low <= least(open,close,high)),
 unique (source_id,symbol,timeframe,open_time_utc)
);
create index market_bars_series_idx on trader_eye.market_bars(source_id,symbol,timeframe,open_time_utc desc);

create table trader_eye.broker_positions (
 id bigint generated always as identity primary key,
 account_id uuid not null references trader_eye.broker_accounts(id),
 ticket bigint not null check (ticket > 0), symbol text not null,
 side text not null check (side in ('BUY','SELL')),
 volume numeric(30,12) not null check (volume > 0),
 price_open numeric(30,12) not null check (price_open >= 0),
 stop_loss numeric(30,12) not null default 0 check (stop_loss >= 0),
 take_profit numeric(30,12) not null default 0 check (take_profit >= 0),
 profit numeric(30,12) not null, opened_at_utc timestamptz not null,
 observed_at_utc timestamptz not null, is_open boolean not null default true,
 raw_payload jsonb not null default '{}'::jsonb,
 unique (account_id,ticket,observed_at_utc)
);
create index broker_positions_current_idx on trader_eye.broker_positions(account_id,is_open,observed_at_utc desc);
create index broker_positions_ticket_idx on trader_eye.broker_positions(account_id,ticket,observed_at_utc desc);

create table trader_eye.broker_orders (
 id bigint generated always as identity primary key,
 account_id uuid not null references trader_eye.broker_accounts(id),
 ticket bigint not null check (ticket > 0), symbol text not null,
 order_type text not null, order_state text not null,
 volume_initial numeric(30,12) not null check (volume_initial >= 0),
 volume_current numeric(30,12) not null check (volume_current >= 0),
 price_open numeric(30,12) not null check (price_open >= 0),
 stop_loss numeric(30,12) not null default 0 check (stop_loss >= 0),
 take_profit numeric(30,12) not null default 0 check (take_profit >= 0),
 setup_at_utc timestamptz not null, done_at_utc timestamptz,
 observed_at_utc timestamptz not null, raw_payload jsonb not null default '{}'::jsonb,
 unique (account_id,ticket)
);
create index broker_orders_account_time_idx on trader_eye.broker_orders(account_id,setup_at_utc desc);

create table trader_eye.broker_order_observations (
 id bigint generated always as identity primary key,
 account_id uuid not null references trader_eye.broker_accounts(id),
 ticket bigint not null check (ticket > 0),
 observed_at_utc timestamptz not null, order_state text not null,
 volume_current numeric(30,12) not null check (volume_current >= 0),
 raw_payload jsonb not null default '{}'::jsonb,
 unique (account_id,ticket,observed_at_utc)
);
create index broker_order_observations_ticket_idx on trader_eye.broker_order_observations(account_id,ticket,observed_at_utc desc);

create table trader_eye.broker_deals (
 id bigint generated always as identity primary key,
 account_id uuid not null references trader_eye.broker_accounts(id),
 deal_ticket bigint not null check (deal_ticket > 0),
 order_ticket bigint, position_id bigint, symbol text not null,
 deal_type text not null, entry_type text not null,
 volume numeric(30,12) not null check (volume >= 0),
 price numeric(30,12) not null check (price >= 0),
 commission numeric(30,12) not null default 0,
 swap numeric(30,12) not null default 0,
 profit numeric(30,12) not null default 0,
 fee numeric(30,12) not null default 0,
 occurred_at_utc timestamptz not null, raw_payload jsonb not null default '{}'::jsonb,
 unique (account_id,deal_ticket)
);
create index broker_deals_account_time_idx on trader_eye.broker_deals(account_id,occurred_at_utc desc);
create index broker_deals_position_idx on trader_eye.broker_deals(account_id,position_id);

create table trader_eye.execution_intents (
 idempotency_key text primary key check (length(trim(idempotency_key)) between 1 and 200),
 account_id uuid not null references trader_eye.broker_accounts(id),
 intent_hash char(64) not null, intent_payload jsonb not null,
 state text not null check (state in ('PREPARED','SUBMISSION_SENT','ACKNOWLEDGED','SUBMISSION_UNKNOWN','REJECTED_BY_BROKER','BROKER_STATE_VERIFIED','POSITION_OPEN','SAFE_HOLD')),
 broker_order_id text, created_at_utc timestamptz not null default now(),
 updated_at_utc timestamptz not null default now()
);
create index execution_intents_account_state_idx on trader_eye.execution_intents(account_id,state,updated_at_utc desc);

create table trader_eye.execution_events (
 sequence bigint generated always as identity primary key,
 idempotency_key text not null references trader_eye.execution_intents(idempotency_key),
 previous_state text, state text not null,
 occurred_at_utc timestamptz not null default now(),
 evidence jsonb not null default '{}'::jsonb
);
create index execution_events_key_sequence_idx on trader_eye.execution_events(idempotency_key,sequence);

create table trader_eye.risk_ledger_entries (
 id bigint generated always as identity primary key,
 account_id uuid not null references trader_eye.broker_accounts(id),
 idempotency_key text not null unique, event_type text not null,
 amount numeric(30,12) not null, currency text not null,
 occurred_at_utc timestamptz not null, source_reference text,
 payload jsonb not null default '{}'::jsonb
);
create index risk_ledger_account_time_idx on trader_eye.risk_ledger_entries(account_id,occurred_at_utc desc);

create table trader_eye.agent_heartbeats (
 agent_id text primary key, account_id uuid references trader_eye.broker_accounts(id),
 agent_version text not null, operating_mode text not null, system_state text not null,
 last_seen_at_utc timestamptz not null, payload jsonb not null default '{}'::jsonb
);

create table trader_eye.analysis_runs (
 id uuid primary key default gen_random_uuid(),
 account_id uuid references trader_eye.broker_accounts(id),
 symbol text not null, timeframe text not null, regime text,
 decision text not null check (decision in ('WAIT','BUY','SELL')),
 confidence numeric(8,7) check (confidence between 0 and 1),
 created_at_utc timestamptz not null default now(),
 input_fingerprint char(64) not null, result_payload jsonb not null
);
create index analysis_runs_symbol_time_idx on trader_eye.analysis_runs(symbol,created_at_utc desc);

create table trader_eye.system_events (
 id bigint generated always as identity primary key,
 event_id uuid not null unique default gen_random_uuid(),
 source text not null,
 severity text not null check (severity in ('DEBUG','INFO','WARNING','ERROR','CRITICAL')),
 event_type text not null, correlation_id text,
 occurred_at_utc timestamptz not null default now(),
 payload jsonb not null default '{}'::jsonb
);
create index system_events_time_idx on trader_eye.system_events(occurred_at_utc desc);
create index system_events_correlation_idx on trader_eye.system_events(correlation_id);

do $$
declare t text;
begin
 foreach t in array array[
  'broker_accounts','account_snapshots','symbol_specs','market_quotes','market_bars',
  'broker_positions','broker_orders','broker_order_observations','broker_deals',
  'execution_intents','execution_events','risk_ledger_entries','agent_heartbeats',
  'analysis_runs','system_events'
 ] loop
  execute format('alter table trader_eye.%I enable row level security',t);
  execute format('revoke all on table trader_eye.%I from public, anon, authenticated',t);
 end loop;
end $$;

grant select,insert,update on trader_eye.broker_accounts,trader_eye.account_snapshots,
 trader_eye.symbol_specs,trader_eye.market_quotes,trader_eye.market_bars,
 trader_eye.broker_positions,trader_eye.broker_orders,trader_eye.broker_order_observations,
 trader_eye.execution_intents,trader_eye.agent_heartbeats,trader_eye.analysis_runs
 to service_role;
grant select,insert on trader_eye.broker_deals,trader_eye.execution_events,
 trader_eye.risk_ledger_entries,trader_eye.system_events to service_role;
grant usage,select on all sequences in schema trader_eye to service_role;
alter default privileges in schema trader_eye revoke all on tables from public,anon,authenticated;
alter default privileges in schema trader_eye revoke all on sequences from public,anon,authenticated;
