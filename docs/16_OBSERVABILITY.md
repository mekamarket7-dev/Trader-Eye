# Observability and Alerting

## Required signals
Agent heartbeat and uptime; MT5 terminal/broker connection; snapshot age;
quote freshness; spread anomalies; journal integrity; local policy age and
signature status; reconciliation status; unknown execution count; broker vs
local position differences; risk utilization; model latency/error/fallback;
build and schema versions.

## Structured event fields
timestamp_utc, severity, component, event_code, correlation_id, state,
action_taken, operator_action_required and sanitized context. Do not log
credentials or unnecessary account data.

## Severity
INFO: expected transitions. WARNING: degraded quality or approaching limits.
CRITICAL: loss of broker connection, unknown execution, journal corruption or
unprotected position. EMERGENCY: immediate risk/control loss.

Every alert states cause, impact, automatic response, operator action and
correlation ID. Alert delivery itself requires health monitoring.
