# Broker Reconciliation Contract

## Purpose and authority

The broker reconciliation engine compares the current MT5 account snapshot, active orders, historical orders, broker deals and local durable execution intents. It is deterministic and read-only. It produces a report; it never submits, modifies, cancels or closes a broker order, and it never advances an execution state automatically.

MT5/broker evidence remains authoritative. Local intent state is not proof that an order exists. A terminal acknowledgement is not proof that a position is open. A missing broker record is not proof of rejection, especially when the broker history window is incomplete.

## Correlation rules

- A local intent is correlated by its immutable `broker_order_id` to an active order, historical order or deal `order_ticket`.
- An open position is correlated through broker deals whose `position_id` equals the MT5 `position_identifier` (not necessarily the current position ticket), and whose originating order ticket maps to a local intent.
- MT5 cash-flow deal types and known non-trading costs are excluded from trade-order correlation. Unknown deal types fail closed.
- Duplicate position/order/deal tickets and multiple intents claiming the same broker order are conflicts.
- Broker orders/deals without a local intent are classified as unmatched broker activity (possibly manual or external); the engine does not claim to know their origin.
- A `SUBMISSION_UNKNOWN`, `SUBMISSION_SENT` or `ACKNOWLEDGED` intent with broker evidence is reported as evidence-found-but-state-not-advanced. A separate guarded state transition with persisted evidence is required.
- A rejected intent with matching broker evidence is a conflict.

## Status behavior

- `CONSISTENT`: broker history and current positions are declared complete and every supplied order/deal/position is consistently linked to a local intent.
- `REVIEW_REQUIRED`: only non-critical evidence gaps exist.
- `SAFE_HOLD`: incomplete history/positions, unmatched broker activity, unresolved submission, duplicate identities, unknown deal types, missing links or contradictory intent state.

The current Windows Agent deliberately marks `history_complete=false`. It requests only the current UTC-day history window and has not yet qualified the terminal's selected account-history range. Therefore the report remains `SAFE_HOLD` and must not be used to authorize new trades.

## Operational integration

The Windows Agent opens a dedicated local `ExecutionStateStore` database (default `runtime/execution-state.sqlite3`) and loads all persisted intents in deterministic order. The reconciliation report is included in the returned snapshot and the hash-chained local event journal as `BROKER_RECONCILIATION`.

The store is local to one account/agent in the current single-owner deployment. Multi-account deployments must isolate intent stores by account and bind each Cloud Agent credential to an explicit broker account identity.

## Important limitations before Demo

- The current MT5 domain snapshots carry the distinct `position_identifier` field for correct deal linkage. They do not yet carry a broker-side client intent tag/comment that can recover correlation when a submission response is lost before an order ticket is known. Such a `SUBMISSION_UNKNOWN` remains unresolved and blocks trading.
- The current runtime does not persist all intents to Supabase or run an automated two-way cloud reconciliation cycle.
- History coverage must include the full relevant lifetime of every open position and every unresolved intent, not merely the current day. The current day-only request is intentionally marked incomplete.
- Broker-specific ticket semantics, deal-type mappings and position/deal linkage must be verified against the actual MT5 account before Demo execution.

This reconciliation layer is a safety gate, not an execution adapter. Demo and live order submission remain disabled.
