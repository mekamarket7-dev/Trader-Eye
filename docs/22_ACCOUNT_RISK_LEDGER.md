# Account Risk Ledger — Engineering Contract

## Purpose

The Account Risk Ledger supplies deterministic account-wide risk state to the
Risk Authority. It is not an AI component and does not submit broker orders.
It consumes validated MT5 evidence and returns `READY` or `SAFE_HOLD` plus a
cash-denominated budget for a possible new trade.

## Required evidence

- Account snapshot bound to the exact login and broker server in the active policy.
- Fresh account and complete open-position snapshots with explicit observation time.
- A fresh quote and current symbol specification for every open position.
- Positive tick size and tick value expressed in the account deposit currency.
- Complete, account-scoped broker-deal history for the configured risk day.
- Verified UTC day-open equity and cash-flow-adjusted equity high-water mark.
- Unique broker-deal idempotency keys and normalized signed amounts in deposit currency.

Missing, stale, future-dated, duplicated, incomplete or inconsistent evidence
fails closed. A missing position quote is not interpreted as zero exposure.
Any active pending order currently forces SAFE_HOLD because its potential fill
risk is not yet reserved in the account ledger. This prevents an order from
filling later and pushing aggregate risk beyond the approved budget.

## Calculations

1. Trading PnL today = current equity − day-open equity − net external cash
   flows since the risk-day boundary. This prevents deposits from disguising a
   loss and withdrawals from appearing as a trading loss.
2. Daily loss = `max(0, -trading PnL today)`; daily loss fraction divides by
   day-open equity.
3. Drawdown = `max(0, cash-flow-adjusted high-water mark − current equity)`;
   drawdown fraction divides by the adjusted high-water mark.
4. Current margin utilization = used margin / current equity. It is compared to
   the policy's maximum margin-utilization fraction.
5. Open-position risk uses the executable liquidation quote (Bid for BUY,
   Ask for SELL), not the original entry price:
   volume × absolute distance from current liquidation price to protective stop
   in ticks × tick value. A breached stop, missing quote, stale quote or missing
   symbol specification produces `SAFE_HOLD`.
6. Remaining daily risk capacity = `max(0, daily loss limit cash − daily loss
   − aggregate open-position stop risk)`.
7. Remaining drawdown capacity = `max(0, adjusted high-water mark × maximum
   drawdown fraction − current drawdown − aggregate open-position stop risk)`.
8. Dynamic new-trade risk budget = `min(current equity × per-trade risk fraction,
   remaining daily risk capacity, remaining drawdown capacity)`.

Existing stop risk is reserved against the daily loss capacity. This is a
conservative estimate, not a guarantee of maximum loss. Gaps, slippage,
commission, swap, financing, liquidity and conversion uncertainty require
additional broker-specific buffers before Demo qualification.

## Hard gates

The ledger returns `SAFE_HOLD` with zero new-trade budget for account/policy
mismatch, expired policy, kill switch, stale account/position/spec/quote data,
incomplete history or positions, duplicate deal or position IDs, wrong deal
currency, unknown non-zero deal components, unprotected positions, breached
stops, maximum open-position count, or excessive margin utilization. Daily-loss
and drawdown limits are also hard stops.

The first risk-day boundary is midnight UTC. Broker-session boundaries,
daylight-saving rules and account-specific reset conventions must be qualified
before production. MT5 tick value is assumed to be in account deposit currency;
this must be confirmed against the actual broker and instrument.

## Still outstanding

- Wire `SQLiteRiskDayStateStore` into a supervised Windows Agent that captures at least every 60 seconds and around UTC midnight; feed it independently verified complete lifetime cash-flow history and pass its anchor/high-water-mark validity into the ledger.
- Reconciliation of every deal to orders, positions and execution intents.
- Currency conversion where tick value is not supplied in deposit currency.
- Correlation, concentration, notional exposure and cross-asset portfolio limits.
- Commission/slippage/gap-risk buffers and broker-specific stress qualification.
- Binding the calculated state into the final Risk Authority pre-trade gate.
- Windows/MT5 integration and Demo forward testing.

This module does not enable order submission or change the repository's
`READ_ONLY` default.


## Durable risk-day state implementation

`SQLiteRiskDayStateStore` stores account-scoped UTC day anchors and cash-flow-adjusted equity high-water marks in a local SQLite WAL database. Account keys are SHA-256 hashed before persistence. The first anchor and each day rollover require a snapshot within the configured midnight window; an intraday startup cannot invent the missing opening equity. The actual anchor timestamp is passed to the ledger as `day_start_utc`.

The high-water mark is adjusted by the change in cumulative lifetime cash flows (deposits increase it; withdrawals reduce it), then compared with current equity. A sampling gap beyond the configured interval, a missed midnight close, or a non-contiguous day permanently invalidates the high-water mark in this implementation. The ledger defaults `high_watermark_valid` to false; callers must explicitly pass a valid persisted state. Missing or invalid continuity returns `SAFE_HOLD` with `HIGH_WATERMARK_CONTINUITY_LOST`.

Nine focused tests cover initial anchor qualification, deposits/withdrawals, restart persistence, UTC rollover, missed sampling, missed rollover, currency mismatch, timestamp conflicts and account isolation. This is a tested persistence primitive now called by the supervised read-only runtime after operator-attested full-history coverage. It is not yet a final risk authorization: actual MT5 history qualification, Windows auto-start/recovery drills and final Risk Authority binding remain open.


## Windows Agent history qualification hook

The read-only runtime now accepts `TRADER_EYE_HISTORY_START_UTC` plus the explicit operator switch `TRADER_EYE_HISTORY_COVERAGE_CONFIRMED=true`. Without both values it continues to request only the UTC-day window and sets `history_complete=false`. With both values it requests the configured lifetime range and still revokes completeness on broker API errors, duplicate history tickets or records outside the configured window. Open positions predating the configured start also block completeness.

When full-history coverage is accepted, the runtime calculates cumulative cash flows from MT5 balance/credit/correction/bonus deal categories and feeds the durable risk-day state store. If the first risk-day anchor is missed, the state store reports unavailable rather than inventing opening equity. This remains an operator-attested path pending real terminal qualification; the foreground supervisor captures every 15 seconds and caches broker history for a default 60-second refresh interval. A first run outside the UTC boundary correctly receives no anchor, so the process must remain running across the next qualified UTC boundary.


## SAFE_HOLD reporting semantics

When required evidence is missing or stale, the ledger returns `null` for risk metrics that cannot be established (daily PnL/loss, drawdown, open-position stop risk and remaining capacity). It does not report an unknown exposure as zero. The new-trade budget remains numeric zero. Consumers must render null as "unknown / not calculable" and must never coerce it to zero.


## MT5 stop-loss valuation

The Windows adapter now reads `trade_tick_value_loss`, not the generic `trade_tick_value`, for stop-loss exposure and sizing. If the connected terminal/broker does not expose a positive loss-side tick value, the domain snapshot records zero and the risk ledger rejects the open-position valuation with `OPEN_POSITION_TICK_VALUE_UNAVAILABLE`. This is intentionally fail-closed. The value's deposit-currency semantics and contract specifications still require qualification against the actual broker account and symbol.


## Risk Authority pre-trade binding

The deterministic pre-trade assessor now requires an `AccountRiskState` produced by the account ledger. The state carries the exact `policy_id` and `policy_version`; assessment rejects a different policy, stale ledger calculation, mismatched account currency/equity/margin utilization, unavailable metrics, or a non-READY ledger. Daily-loss, drawdown, open-position count and remaining risk budget are read from the ledger, not from an AI-generated proposal.

The proposal contains market/order parameters only; it cannot supply margin assumptions. Approved volume is calculated from the ledger's remaining new-trade risk budget, loss-side tick value, stop distance and broker volume step. The exact proposed volume is passed to MT5 `order_calc_margin` (a hypothetical calculation API, not an order submission). The returned broker-calculated margin must be finite and positive, fit within free margin, and keep projected margin utilization strictly below the policy limit. A missing calculator, API error or invalid result returns SAFE_HOLD. The entry must equal the current executable quote side (ask for BUY, bid for SELL). Any missing/invalid account-risk evidence returns `SAFE_HOLD`; it cannot be overridden by the model.

The Windows Agent now loads a signed policy from `LocalPolicyCache`, converts the verified broker history into typed ledger deals, calculates the policy-bound `AccountRiskState`, and journals the result. A missing/expired/corrupt policy, incomplete history, unavailable day anchor, stale account evidence or invalid high-water-mark continuity produces `SAFE_HOLD`. This still does not enable order submission: a trusted policy issuer/distribution workflow, actual MT5 qualification, demo execution implementation and end-to-end recovery tests remain open.


## Runtime policy configuration

The Windows Agent accepts `TRADER_EYE_POLICY_VERIFY_KEY_B64`, an Ed25519 public verification key of exactly 32 bytes, and a `TRADER_EYE_POLICY_CACHE` path. The private signing key remains only with a trusted policy issuer/Cloud Core and is never installed on Windows Agents. The cache verifies Ed25519, account binding, policy expiry and monotonic policy versions. The public verification key is distinct from the Cloud Agent ingress HMAC key.

No policy is bundled by default. If the cache or public verification key is absent, the runtime explicitly reports `account_risk_state_status=SAFE_HOLD` and does not invent risk limits. A signed policy issuer, operator approval workflow and authenticated policy delivery are not yet deployed.


The Windows policy installer is available as `python -m trader_eye_agent.policy_install <signed-envelope.json>`. It accepts only the Ed25519 public key, validates signature/expiry/identity/version, and atomically installs the envelope. Key generation, private-key custody, signing and rotation requirements are documented in `docs/28_POLICY_SIGNATURES.md`. The production policy issuer and automatic policy-sync endpoint remain unimplemented.


The trusted issuer signing utility is `scripts/sign_risk_policy.py`. It reads the private Ed25519 key only from `TRADER_EYE_POLICY_PRIVATE_KEY_B64` in the issuer environment and emits a signed envelope. That private key must never be configured on the Windows Agent.


## Broker-calculated hypothetical margin

The pre-trade assessor no longer accepts a model- or proposal-supplied margin-per-lot estimate. It requires a trusted callback that invokes the connected MT5 terminal's `order_calc_margin` for the exact risk-sized volume, side and current executable entry price. This API calculates hypothetical margin only; it does not create, send, modify or close an order. Missing, failed, non-finite or non-positive results fail closed. The approved size remains bounded by both the cash risk budget and the broker-reported free-margin capacity.


## Pending-order safety gate

The Windows runtime now passes every active MT5 pending order into the account
risk calculation. Until the system values pending-order stop risk against its
intended entry, accounts for partial fills and reserves that risk alongside
open positions, any pending order produces `PENDING_ORDERS_RISK_UNQUALIFIED`
and a zero new-trade budget. This is deliberately conservative and has a
dedicated regression test. It is not a permanent restriction; the later
pending-order risk model must be qualified against MT5 order semantics before
this gate can be relaxed.


The daily-risk and maximum-drawdown budgets are now independent hard ceilings.
The same reserved open-position stop risk is deducted from both. The new-trade
cash budget is the minimum of equity-scaled per-trade risk, remaining daily
capacity and remaining drawdown capacity. The pre-trade assessor and persistence
adapter reject any READY state whose proposed cash budget exceeds drawdown
headroom.


## Drawdown headroom persistence

The deterministic ledger now calculates an independent remaining maximum-drawdown
capacity and caps the new-trade budget by the minimum of per-trade equity risk,
remaining daily-loss capacity and remaining drawdown capacity. The pre-trade
assessor and persistence adapter both reject a READY state if its budget exceeds
the drawdown headroom.

Supabase migration `20261224134722_add_remaining_drawdown_capacity_to_account_risk_states`
has been applied. The dedicated numeric column and READY-state non-null check
were verified directly in the hosted database. The full account-risk payload
continues to be retained for audit/evidence hashing.


The pre-trade assessor independently verifies that the ledger's new-trade
budget does not exceed any of its three source ceilings: remaining daily-loss
capacity, remaining maximum-drawdown capacity, or current equity multiplied by
the signed per-trade risk fraction. Missing capacity metrics or any mismatch
returns SAFE_HOLD before volume sizing.


## Runtime deal-input validation

`RiskLedgerDeal` validates the runtime type of its category, currency, idempotency
key and Decimal amount. An unrecognized category is rejected at construction
rather than silently skipped by the ledger's identity-based category branches.
This is a fail-closed boundary for callers outside the Windows Agent as well.


## Independent total open-risk ceiling

The signed policy now includes `max_total_open_risk_fraction`, constrained to
be at least the per-trade risk fraction and no greater than the daily-loss
fraction. The ledger computes current stop-risk across every open position and
reserves it against this separate equity-based ceiling. The new-trade cash
budget is the minimum of per-trade, remaining daily-loss, remaining drawdown,
and remaining total-open-risk capacity. If existing open risk already exceeds
the signed ceiling, the ledger returns SAFE_HOLD. The ceiling scales with current
Equity but cannot be raised by an AI proposal.


## Per-symbol concentration ceiling

The signed policy also includes `max_symbol_open_risk_fraction`, constrained
to be at least the per-trade fraction and no greater than the total-open-risk
fraction. The ledger records `open_risk_by_symbol` and enters SAFE_HOLD if any
single symbol's current stop risk exceeds its signed equity-based cap. Before
sizing a new trade, pre-trade assessment subtracts the current open risk for
that symbol from its symbol cap. Cloud Core validates that the per-symbol map
is well-formed and sums exactly to total open-position risk before persisting
a READY state.

This is a deterministic instrument-concentration control, not a statistical
correlation model. Cross-symbol/currency correlation, gap risk and execution
cost buffers remain separate qualification work.


## Additional input-integrity gates

The ledger now validates completeness flags as actual booleans (not truthy
integers/strings), evidence-age limits as positive integers, and equity anchors
as finite positive Decimals. It also rejects an internally inconsistent
cash-flow-adjusted high-water mark below the verified risk-day opening equity.
These checks prevent malformed callers or corrupted persisted state from
producing a READY budget. Regression tests cover each case.
