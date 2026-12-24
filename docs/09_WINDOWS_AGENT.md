# Windows Agent — foundation plan

Components: Host, MT5 adapter, local state, policy cache, position manager, execution supervisor, reconciliation, risk, connectivity, security and notifications.

Initial delivery is a read-only host and broker adapter. It must expose health and read account/symbol/quote/order/position state without importing any order-submission capability.

Cloud disconnect policy: block new entries; continue only explicitly permitted local position supervision while MT5/broker remain healthy and cached policy is valid. On recovery, reconcile before resuming.

If Windows, the agent, MT5 or broker connectivity fails, the system cannot claim local management is active.
