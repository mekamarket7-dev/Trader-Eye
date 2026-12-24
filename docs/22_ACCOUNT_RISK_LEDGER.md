# Account Risk Ledger — Engineering Contract

## Purpose

The Account Risk Ledger supplies deterministic, account-wide risk state to the
Risk Authority. It is not an AI component and does not submit broker orders.
The current implementation is a pure calculation module; persistent ingestion,
broker reconciliation and live Windows operation remain separate acceptance
gates.

## Inputs and evidence requirements

- One validated MT5 account snapshot, bound to the exact login and broker server
  in the active risk policy.
- Complete, account-scoped open-position snapshot.
- Symbol specifications for every open position, including positive tick size
  and tick value expressed in the account deposit currency.
- Complete broker-deal history for the configured risk day.
- A UTC day-open equity baseline.
- A cash-flow-adjusted equity high-water mark.
- Unique broker-deal idempotency keys and normalized signed amounts in the
  account deposit currency.

Unknown or incomplete evidence returns SAFE_HOLD; it never becomes a zero
exposure or zero-loss assumption.

## Calculations

1. Trading PnL today = current equity − day-open equity − net external cash
   flows since the risk-day boundary. This captures realized and floating
   account PnL while preventing deposits from disguising a loss or withdrawals
   from appearing as a trading loss.
2. Daily loss = max(0, − trading PnL today).
3. Daily loss fraction = daily loss / day-open equity.
4. Drawdown = max(0, cash-flow-adjusted high-water mark − current equity).
   Drawdown fraction divides by the adjusted high-water mark.
5. Open position risk = sum of volume × stop distance in ticks × tick value
   for all positions with valid protective stops and complete symbol specs.
6. Remaining daily risk capacity = max(0, daily loss limit cash − daily
   loss − open position risk).
7. Dynamic new-trade risk budget = min(current equity × policy risk fraction,
   remaining daily risk capacity).

The calculation is conservative: existing stop risk is reserved against the
daily loss capacity. Stop-risk estimates do not include gap risk, slippage,
commission, swap or currency-conversion uncertainty. Those require explicit
policy buffers and broker-specific qualification before Demo execution.

## Fail-closed conditions

Account/policy mismatch, expired policy, kill switch, incomplete broker history
or positions, duplicate deal identifiers, future timestamps, currency mismatch,
unclassified non-zero deal components, missing symbol specs, missing/invalid
protective stops, or unavailable tick value result in SAFE_HOLD and a zero
new-trade budget.

The risk-day boundary is explicitly supplied as midnight UTC in this first
implementation. Broker-session boundaries, daylight-saving rules and account
specific reset conventions must be qualified before production.

## Not yet implemented

- Durable ledger ingestion and idempotent persistence into
  trader_eye.risk_ledger_entries.
- Reconciliation of every MT5 deal to orders, positions and execution intents.
- High-water-mark and day-open baseline lifecycle management across restarts.
- Correlation, concentration, notional exposure and margin aggregation.
- Commission/slippage/gap-risk buffers and conversion handling.
- Windows/MT5 integration and Demo forward testing.

This module does not enable order submission or change the repository's
READ_ONLY default.
