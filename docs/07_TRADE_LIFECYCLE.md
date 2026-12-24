# Trade Lifecycle

## Candidate lifecycle
OBSERVING -> CONTEXT_READY -> ANALYSIS_RUNNING -> SCENARIO_READY ->
TRADE_CANDIDATE -> RISK_CHECK -> REJECTED or APPROVED -> EXECUTION_PREPARED.
DATA_INVALID produces DATA_BLOCKED; unresolved evidence conflict produces
WAIT_CONFLICT; expiry produces EXPIRED.

## Broker execution lifecycle (future demo-only phase)
EXECUTION_PREPARED -> SUBMISSION_SENT -> ACKNOWLEDGED or SUBMISSION_UNKNOWN
or REJECTED_BY_BROKER -> BROKER_STATE_VERIFIED -> POSITION_OPEN.
An acknowledgement is not proof of a position. Verification requires broker
orders, deals and positions. Unknown outcomes block retry until reconciliation.

## Position lifecycle
POSITION_OPEN -> PROTECTED -> MANAGING -> PARTIALLY_CLOSED / MODIFY_PENDING /
EXIT_PENDING -> CLOSED -> POST_TRADE_REVIEW.

## Invariants
Persist intent and idempotency key before an external side effect. Every state
transition has a guard, timestamp, actor and correlation ID. Restart recovery
queries broker truth before resuming. No state machine transition authorizes
risk by itself; the independent Risk Authority must approve.
