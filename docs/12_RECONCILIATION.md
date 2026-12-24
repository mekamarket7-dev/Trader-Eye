# Reconciliation and recovery

MT5/broker is the source of truth for actual orders, deals and positions.

## Implemented foundation
The deterministic reconciliation package compares successive broker position
snapshots by ticket and reports newly observed/disappeared positions, volume
changes, entry changes and protective-level changes. The Windows Agent now
loads the last valid broker snapshot from the local journal, computes a
read-only reconciliation report, and persists that report and position
observations with each capture. A first snapshot is explicitly a baseline,
not evidence that reconciliation is complete.

The journal exposes bounded event reads and latest-event lookup. This is not
yet a complete startup recovery workflow: order/deal history, identity changes,
manual trade attribution, snapshot freshness policy, and unresolved execution
handling remain open.

## Recovery sequence
1. Enter RECOVERY / block new entries.
2. Validate terminal and broker connectivity.
3. Read account, open orders, positions and recent deals.
4. Compare broker state with durable local journal.
5. Resolve manual changes, missing events and unknown submissions.
6. Record reconciliation evidence.
7. Resume only when state is consistent and policy is valid.

Unresolved differences mean SAFE_HOLD and operator alert. Never infer that an
order failed merely because an acknowledgement timed out.
