# Agent Protocol

## Trust model
Agents are advisory computation units, not principals with execution authority.
They receive least-privilege, versioned input contracts and return typed results.
They cannot call MT5, mutate risk policy, access credentials or place orders.

## Required request metadata
message_id, schema_version, created_at_utc, expires_at_utc, correlation_id,
agent_id/version, task type, symbol/timeframe and input provenance.

## Required response metadata
request/message correlation, agent/model/provider version where applicable,
started/completed UTC, status, latency, structured output, evidence references,
limitations and error/fallback information. A failed, late, malformed or
expired response is not approval.

## Orchestration
Apply bounded concurrency, timeouts, retry budgets, circuit breakers and cost
budgets. Retry only idempotent read/analysis requests. Record prompt/template
and model versions without logging secrets or unnecessary personal data.
External content is untrusted input and cannot change system instructions.

## Conflict handling
Resolve by source quality/freshness, regime suitability, measurable evidence,
out-of-sample validation and independence—not vote count. Unresolved conflict
must abstain.
