# Position Management

Position management is deterministic and local to the Windows Agent. It must
continue during Cloud Core loss only while Windows, Agent, MT5 and broker
connectivity remain healthy and a valid local policy permits the action.

## Implemented read-only observer
The current observer reports missing SL/TP, inconsistent ordering between
both protective levels, missing quotes and side-aware mark prices. It does not
modify, close, or claim to protect a position. A broker-side stop may be moved
past entry by a valid break-even/trailing policy; this alone is not classified
as invalid.

## Initial read-only stage
Observe positions, protective SL/TP, exposure and broker timestamps. Detect
manual/unknown positions, stale snapshots and differences from the previous
observation. Do not modify or close anything in this phase.

## Future demo controls
Break-even, trailing stop, partial close and time-based exit must be strategy
versioned, policy bounded, broker-capability aware and independently tested.
Never widen a stop to increase risk unless a separately approved policy allows
it. A rejected protection update means the position is not confirmed protected.

## Failure behavior
MT5/broker disconnection means no claim of active management. Broker-side SL/TP
is the primary protection when available, subject to gaps and slippage.
Shutdown does not imply close-all. Kill switch semantics must be explicit.
