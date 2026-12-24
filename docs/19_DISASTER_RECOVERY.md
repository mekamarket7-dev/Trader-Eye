# Disaster Recovery

## Recovery priority
1. Prevent new entries.
2. Preserve broker-side protection and avoid unverified modifications.
3. Restore host, terminal and local journal.
4. Reconcile broker account/orders/deals/positions.
5. Validate policy, time synchronization, data freshness and component health.
6. Resume only the explicitly approved operating mode.

## Journal recovery
Take a filesystem-consistent backup including SQLite database and WAL state.
Run journal hash-chain verification before consuming events. Corruption or
sequence gaps enter SAFE_HOLD; do not silently repair or discard records.
Restore a known-good backup and compare against broker truth.

## Broker recovery
Read account, symbol specifications, orders, positions and recent deals.
Classify manual, unknown and application-owned positions. Resolve every
unknown submission and mismatch before new entries. The broker remains
authoritative for actual positions.

## Drills
Test process crash, machine restart, MT5 restart, broker disconnect, cloud
disconnect, corrupt journal and backup restore in a demo environment. Record
time to detect, recover and reconcile, plus unresolved discrepancies.
