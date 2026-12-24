# Trade Lifecycle

## Candidate lifecycle
OBSERVING -> CONTEXT_READY -> ANALYSIS_RUNNING -> SCENARIO_READY ->
TRADE_CANDIDATE -> RISK_CHECK -> REJECTED or APPROVED -> EXECUTION_PREPARED.
DATA_INVALID produces DATA_BLOCKED; unresolved evidence conflict produces
WAIT_CONFLICT; expiry produces EXPIRED.

## Broker execution lifecycle
PREPARED -> SUBMISSION_SENT -> ACKNOWLEDGED or SUBMISSION_UNKNOWN
or REJECTED_BY_BROKER -> BROKER_STATE_VERIFIED -> POSITION_OPEN.
SAFE_HOLD is reachable from non-terminal states when an invariant or evidence
check fails. A broker acknowledgement is not proof of a position. Verification
requires broker orders, deals and positions.

The ExecutionStateStore persists intents and state transitions in SQLite
(WAL + FULL synchronous durability). idempotency_key is unique, and reuse
with a different canonical intent is rejected. Transitions use an immediate
SQLite transaction and are checked against an explicit allow-list.

A SUBMISSION_UNKNOWN state cannot transition back to SUBMISSION_SENT.
It can only be resolved by broker reconciliation to a verified broker state,
an evidenced broker rejection, or SAFE_HOLD. Restart recovery reads the
persisted state; it must query broker truth before any further action.

## Invariants
Persist intent and idempotency key before an external side effect. Persist
SUBMISSION_SENT before calling the broker. A timeout or lost response after
that point is SUBMISSION_UNKNOWN, never an automatic retry. Every transition
has a timestamp, state and evidence payload. No state machine transition
authorizes risk by itself; the independent Risk Authority must approve.

The current implementation is a durable state/ledger primitive only. It does
not contain a broker submission adapter and does not authorize demo or live
orders. A single execution-store writer per agent instance is required until
multi-process coordination is explicitly implemented and tested.
