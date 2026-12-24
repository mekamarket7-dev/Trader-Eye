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

By default the Windows Agent marks `history_complete=false` and requests only the current UTC-day window. An operator may configure `TRADER_EYE_HISTORY_START_UTC` and explicitly attest `TRADER_EYE_HISTORY_COVERAGE_CONFIRMED=true` only after selecting "All History" in the terminal and verifying the earliest available account deal/order date. The agent rejects the attestation if broker history calls fail, duplicate tickets are returned, or an open position predates the configured start. This is an operator attestation, not cryptographic proof from MT5; it must be audited and independently qualified before Demo use.

## Operational integration

The Windows Agent opens a dedicated local `ExecutionStateStore` database (default `runtime/execution-state.sqlite3`) and loads all persisted intents in deterministic order. The reconciliation report is included in the returned snapshot and the hash-chained local event journal as `BROKER_RECONCILIATION`.

The store is local to one account/agent in the current single-owner deployment. Multi-account deployments must isolate intent stores by account and bind each Cloud Agent credential to an explicit broker account identity.

## Important limitations before Demo

- The current MT5 domain snapshots carry the distinct `position_identifier` field for correct deal linkage. They do not yet carry a broker-side client intent tag/comment that can recover correlation when a submission response is lost before an order ticket is known. Such a `SUBMISSION_UNKNOWN` remains unresolved and blocks trading.
- The current runtime does not persist all intents to Supabase or run an automated two-way cloud reconciliation cycle.
- History coverage must include the full relevant lifetime of every open position and every unresolved intent. The default day-only request is intentionally marked incomplete. The opt-in history start and operator attestation are implemented, but still require actual terminal "All History" qualification and review of every unresolved intent.
- Broker-specific ticket semantics, deal-type mappings and position/deal linkage must be verified against the actual MT5 account before Demo execution.

This reconciliation layer is a safety gate, not an execution adapter. Demo and live order submission remain disabled.


## Supervised runtime and history refresh

The Windows Agent entry point now runs a foreground supervisor until SIGINT/SIGTERM, with a configurable capture interval (default 15 seconds), bounded exponential retry backoff (default maximum 60 seconds), graceful stop and local journal preservation. The most recent successfully retrieved broker history is cached in memory and refreshed at a separate interval (default 60 seconds), while account, current positions, active orders, symbol specifications and quotes are refreshed every cycle. A history refresh error revokes `history_complete` until a successful refresh; stale history is never silently treated as complete.

This is a supervised foreground process, not yet a registered Windows Service or Task Scheduler deployment. Watchdog/auto-start installation, process crash/reboot drills, Windows Credential Manager integration and actual MT5 terminal qualification remain open.


## Durable intent creation-time coverage

The local execution-intent store now persists an immutable `created_at_utc` and a `created_at_verified` flag. New intents are verified at prepare time. Existing databases are migrated by recovering the original timestamp from the first append-only `PREPARED` event; legacy rows without that event retain an unverified flag. Full-history attestation is rejected if any intent's creation time is unverified or predates `TRADER_EYE_HISTORY_START_UTC`. The runtime no longer uses `updated_at_utc` as a substitute for creation time.


## Open-position origin verification

For each current MT5 position, reconciliation now requires that deals linked
through `position_identifier` retain the same symbol and include at least one
opening/in-out entry (`DEAL_ENTRY_IN=0` or `DEAL_ENTRY_INOUT=2`) whose
originating order ticket maps to a local execution intent. A closing-only deal
or a cross-symbol position link is not accepted as proof of the position's
origin and produces SAFE_HOLD. This remains read-only; it never advances an
execution intent automatically.


Non-trading commission/fee/balance deal rows are excluded from position-origin
linkage. Some brokers may associate a cost row with a position identifier while
leaving its symbol empty; only BUY/SELL trade deals are valid evidence of the
position's opening origin. The full account ledger still retains and classifies
those cost rows separately.


### Origin proof hardening

For every current open position, a linked MT5 position identifier is not enough
by itself. The linked trade-deal history must contain an opening or INOUT entry
(`entry_type` 0 or 2), that deal's order ticket must map to a local execution
intent, and its symbol must equal the position symbol. Closing-only deals and
cross-symbol links produce SAFE_HOLD. Non-trading commission/fee rows are not
used as position-origin evidence, even if the broker associates them with a
position identifier.


## Broker-side intent tag

The reconciliation package now exposes
`build_broker_intent_tag(account_login, broker_server, idempotency_key)`.
It derives an account-scoped positive 63-bit MT5 `magic` value and a
28-character `TE1-...` comment tag from SHA-256. Active and historical order
snapshots preserve both fields; trade deals preserve MT5 magic. Reconciliation
can use this evidence when the broker accepted an order but the local process
lost the response and never persisted its ticket.

A matching tag is evidence, not an automatic state transition. The report
marks a `SUBMISSION_UNKNOWN` intent as
`INTENT_EVIDENCE_FOUND_NEEDS_STATE_ADVANCE`; a guarded operator/state-machine
transition must still attach the broker ticket. Conflicting non-empty comments,
duplicate local magic values, or a deal ticket/magic contradiction fail closed.
Non-trading cost rows are never used as tag evidence. This tag must be included
by the future MT5 submission adapter before Demo Execution can be enabled.


### Limits of the deterministic tag

The SHA-256-derived magic/comment pair is an identifier for correlation, not a
cryptographic authentication mechanism. A broker or user can rewrite order
comments, and an informed actor could deliberately copy a visible tag. The
reconciler therefore treats it as supporting evidence only, requires account
scope, rejects conflicting fields/collisions, and never advances intent state
automatically. The future submission adapter must apply the tag before order
submission and broker-specific retention/truncation behavior must be tested on
Demo before this reconciliation path can be considered qualified.
