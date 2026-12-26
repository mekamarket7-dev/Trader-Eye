# Trader Eye — Unified Decision Pipeline

**Status:** Implementation increment; Stage B remains IN_PROGRESS.  
**Code baseline:** `9775b2e9a9908d038dc4b431f48b24974a635efc`  
**Execution mode:** READ_ONLY. No order-send, modify, or close capability is introduced.

## Decision path

`Broker snapshot → Market Data Quality → Closed OHLC Quality → Scenario Evidence → MTF → Event Risk → Risk Authority → Cost Gate → Decision Trace`

The pipeline is fail-closed. Missing, stale, mismatched, future-dated, or incomplete evidence cannot be converted into an eligible decision by an AI model or fallback.

## Authority boundaries

- Broker is authoritative for account identity, equity/margin, quotes, symbol specifications, positions, orders, deals, and hypothetical margin.
- Signed RiskPolicy and AccountRiskState own risk budgets, approved volume, daily loss/drawdown capacity, and open-risk limits.
- AI/analysis evidence may propose a direction and setup, but cannot set account equity, margin, risk budget, approved volume, broker symbol metadata, or broker quote.
- `TradeProposal.target_price` is explicit and directionally validated. The cost model does not accept a hidden AI-controlled target.
- The Windows runtime overwrites candidate account/quote/spec/risk fields from fresh broker-owned state and uses the broker margin calculator.
- Runtime ignores candidate `request.cost_inputs` and requires a trusted `cost_profiles` registry injected by the host. This registry is currently empty in `main.py`; therefore the runtime rejects candidate evaluation with `BROKER_CALIBRATED_COST_PROFILE_UNAVAILABLE`. This is intentional until broker calibration is completed.
- No AI agent or cost fallback can bypass data quality, risk, cost, or audit gates.

## Decision outcomes

| Outcome | Meaning |
|---|---|
| `WAIT` | Conditions such as closed broker session or unresolved setup do not justify entry now. |
| `SAFE_HOLD` | Required data, identity, policy, cost, or audit evidence is missing/uncertain. |
| `REJECT` | A known policy or economic gate rejects the candidate. |
| `ELIGIBLE_FOR_DEMO_REVIEW` | All code-level gates passed and trace was persisted; this is review-only, not an execution authorization. |

A missing trace recorder, failed trace persistence, or broken trace chain prevents Demo-review eligibility.

## Audit trace

The decision trace stores:

- Canonical input fingerprint, account/policy/code identity, model versions, and decision timestamp.
- Market-data and OHLC quality reports.
- Scenario/MTF/event gate outcomes and reason codes.
- Full risk assessment and cost report evidence, including approved volume and cost calculations.
- Deterministic decision ID and trace hash.

SQLite persistence uses WAL and FULL synchronous mode, idempotent decision IDs, append-only triggers blocking UPDATE/DELETE, and a hash chain bound to account login and decision ID. The runtime verifies the chain at startup and before candidate evaluation. This is tamper-evident local evidence, not a substitute for external backups or a protected signing service.

## Runtime integration

`ReadOnlyAgentRuntime.evaluate_trade_candidate`:

1. Verifies the local audit chain.
2. Refreshes the read-only broker snapshot and risk ledger.
3. Requires a fresh signed policy and matching account/policy identity.
4. Requires a configured broker-calibrated cost profile for the exact symbol.
5. Verifies the candidate OHLC bars match the durable local broker history.
6. Refreshes account, quote, and symbol specification from the broker.
7. Calls the unified pipeline with the broker hypothetical-margin calculator and durable trace store.

The main Windows entry point provisions the local trace database using `TRADER_EYE_DECISION_TRACE_DB`. It does not provision cost profiles or activate execution.

## Automated evidence

On code SHA `9775b2e9a9908d038dc4b431f48b24974a635efc`:

- CI #408: 350 tests passed; Ruff formatting/lint and Mypy passed; distributions and Cloud Core container build passed.
- Empty PostgreSQL migration rebuild passed, including RLS, least-privilege grants, and principal isolation.
- Security secret scan and dependency audit passed.
- Package Check passed.

## Remaining Stage B blockers

1. Implement a versioned, broker-calibrated cost-profile registry from actual JustMarkets symbol/commission/swap/slippage/latency evidence.
2. Implement and qualify broker session calendars; expected OHLC bar times must be based on a verified calendar, not a guessed weekend rule.
3. Connect actual scenario/school routing, MTF, and qualified news/event feeds to the runtime candidate path with source IDs, freshness, counter-evidence, invalidation, and model versions.
4. Add runtime happy-path and adversarial integration tests with injected trusted profiles, then perform Windows/MT5 qualification on the owner's device.
5. Keep READ_ONLY until all independent Demo gates and explicit approval are completed.

## Explicit non-claims

- CI success does not prove MT5 connectivity or broker execution.
- Synthetic/unit fixtures do not constitute real broker-data Walk-Forward or Out-of-Sample evidence.
- No profitability, win-rate, or return guarantee is claimed.
- No production migration, cloud deployment, paid resource, Demo order, or Live order was activated.
