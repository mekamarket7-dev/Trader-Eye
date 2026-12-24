# Reconciliation and recovery

MT5/broker is the source of truth for actual orders, deals and positions.

Recovery sequence:
1. Enter RECOVERY / block new entries.
2. Validate terminal and broker connectivity.
3. Read account, open orders, positions and recent deals.
4. Compare broker state with durable local journal.
5. Resolve manual changes, missing events and unknown submissions.
6. Record reconciliation evidence.
7. Resume only when state is consistent and policy is valid.

Unresolved differences mean SAFE_HOLD and operator alert. Never infer that an order failed merely because an acknowledgement timed out.
