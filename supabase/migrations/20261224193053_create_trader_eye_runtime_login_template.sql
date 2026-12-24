-- Dedicated Cloud Core login identity template. Keep NOLOGIN until an operator
-- provisions a unique password and stores the matching URL in the runtime secret manager.
CREATE ROLE trader_eye_runtime
  NOLOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;

GRANT trader_eye_backend TO trader_eye_runtime;

COMMENT ON ROLE trader_eye_runtime IS
  'Trader Eye Cloud Core runtime identity; operator must explicitly enable LOGIN and provision a unique secret before deployment.';
