-- RLS policies grant the restricted backend group access only to ingestion tables.
CREATE POLICY trader_eye_backend_select ON trader_eye.broker_accounts FOR SELECT TO trader_eye_backend USING (true);
CREATE POLICY trader_eye_backend_insert ON trader_eye.broker_accounts FOR INSERT TO trader_eye_backend WITH CHECK (true);
CREATE POLICY trader_eye_backend_update ON trader_eye.broker_accounts FOR UPDATE TO trader_eye_backend USING (true) WITH CHECK (true);

CREATE POLICY trader_eye_backend_select ON trader_eye.account_snapshots FOR SELECT TO trader_eye_backend USING (true);
CREATE POLICY trader_eye_backend_insert ON trader_eye.account_snapshots FOR INSERT TO trader_eye_backend WITH CHECK (true);

CREATE POLICY trader_eye_backend_select ON trader_eye.symbol_specs FOR SELECT TO trader_eye_backend USING (true);
CREATE POLICY trader_eye_backend_insert ON trader_eye.symbol_specs FOR INSERT TO trader_eye_backend WITH CHECK (true);

CREATE POLICY trader_eye_backend_select ON trader_eye.broker_positions FOR SELECT TO trader_eye_backend USING (true);
CREATE POLICY trader_eye_backend_insert ON trader_eye.broker_positions FOR INSERT TO trader_eye_backend WITH CHECK (true);
CREATE POLICY trader_eye_backend_update ON trader_eye.broker_positions FOR UPDATE TO trader_eye_backend USING (true) WITH CHECK (true);

CREATE POLICY trader_eye_backend_select ON trader_eye.broker_orders FOR SELECT TO trader_eye_backend USING (true);
CREATE POLICY trader_eye_backend_insert ON trader_eye.broker_orders FOR INSERT TO trader_eye_backend WITH CHECK (true);
CREATE POLICY trader_eye_backend_update ON trader_eye.broker_orders FOR UPDATE TO trader_eye_backend USING (true) WITH CHECK (true);

CREATE POLICY trader_eye_backend_select ON trader_eye.broker_order_observations FOR SELECT TO trader_eye_backend USING (true);
CREATE POLICY trader_eye_backend_insert ON trader_eye.broker_order_observations FOR INSERT TO trader_eye_backend WITH CHECK (true);

CREATE POLICY trader_eye_backend_select ON trader_eye.broker_deals FOR SELECT TO trader_eye_backend USING (true);
CREATE POLICY trader_eye_backend_insert ON trader_eye.broker_deals FOR INSERT TO trader_eye_backend WITH CHECK (true);

CREATE POLICY trader_eye_backend_select ON trader_eye.risk_ledger_entries FOR SELECT TO trader_eye_backend USING (true);
CREATE POLICY trader_eye_backend_insert ON trader_eye.risk_ledger_entries FOR INSERT TO trader_eye_backend WITH CHECK (true);

CREATE POLICY trader_eye_backend_select ON trader_eye.agent_heartbeats FOR SELECT TO trader_eye_backend USING (true);
CREATE POLICY trader_eye_backend_insert ON trader_eye.agent_heartbeats FOR INSERT TO trader_eye_backend WITH CHECK (true);
CREATE POLICY trader_eye_backend_update ON trader_eye.agent_heartbeats FOR UPDATE TO trader_eye_backend USING (true) WITH CHECK (true);
