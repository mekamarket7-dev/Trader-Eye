# Trader Eye — Unified Decision Pipeline

**Status:** Stage B implementation increment; overall Stage B remains IN_PROGRESS.  
**Code baseline:** `93347c64c0ef9476bef72e3792f6a4c71fb74442`  
**Execution mode:** READ_ONLY. No order-send, modify, or close capability exists.

## Decision path

`Broker snapshot → Market Data Quality → Closed OHLC Quality → Regime → Scenario/Schools → MTF → Event Risk → Risk Authority → Cost Gate → Decision Trace`

The pipeline is fail-closed. Missing, stale, mismatched, future-dated, or incomplete evidence cannot be converted into an eligible decision by an AI model or fallback.

## Authority boundaries

- Broker is authoritative for account identity, equity/margin, quotes, symbol specifications, positions, orders, deals, and hypothetical margin.
- Signed RiskPolicy and AccountRiskState own risk budgets, approved volume, daily loss/drawdown capacity, and open-risk limits.
- AI/analysis evidence may propose a direction and setup, but cannot set account equity, margin, risk budget, approved volume, broker symbol metadata, broker quote, or execution permission.
- Market regime is recalculated from closed candidate bars using locally configured per-symbol/timeframe thresholds.
- `TradeProposal.target_price` is explicit and directionally validated.
- Windows runtime ignores candidate-supplied broker/cost/account/risk values. It verifies candidate bars against durable broker history and refreshes account, quote, symbol specification, and margin through the read-only broker adapter.
- The cost registry stores only calibrated cost terms; live trade geometry, volume, quote, spread, and symbol economics are assembled from the current proposal and broker snapshot.
- Session status is sourced from a versioned broker UTC calendar. News status is accepted only after a qualified fresh event feed returns CLEAR.
- No AI agent or cost fallback can bypass data quality, risk, cost, or audit gates.

## Broker evidence registry

`trader_eye_risk.broker_evidence` provides:

- Versioned per-broker/per-symbol/per-account-currency cost profiles.
- Source IDs, source SHA-256, calibration time, expiry, and currency consistency checks.
- Separate `BrokerCostTerms`, avoiding fabricated entry/stop/target/volume/quote values inside a calibration profile.
- Versioned UTC weekly session windows, explicit holidays, source provenance, and validity window.
- A pinned-file loader that rejects a registry unless its full-file SHA-256 matches the host-provided expected hash.

Windows configuration:

- `TRADER_EYE_BROKER_EVIDENCE_FILE`
- `TRADER_EYE_BROKER_EVIDENCE_SHA256`

Both variables must be set together. If absent, the agent may continue read-only observation, but candidate evaluation fails closed with `BROKER_EVIDENCE_REGISTRY_NOT_CONFIGURED`. The configuration format and operator checks are in `docs/44_BROKER_EVIDENCE_CONFIGURATION_AR.md`.

No JustMarkets calibration values or session hours are embedded in the repository. The code contract is implemented; actual broker evidence remains to be collected, reviewed, and loaded by the operator.

## Analysis orchestration

`ReadOnlyAgentRuntime.evaluate_analyzed_candidate` now joins the in-process analysis gates:

1. Requires closed broker OHLC bars and the exact symbol/timeframe regime calibration.
2. Recalculates regime from those bars.
3. Synthesizes scenario evidence from independent school/agent evidence, requiring fresh evidence, counter-evidence, source IDs, and configured school coverage.
4. Evaluates MTF alignment from fresh timeframe evidence without majority voting.
5. Evaluates scheduled event risk only when the feed source is qualified and fresh.
6. Derives model-version evidence from the submitted agent evidence.
7. Passes the resulting reports to the single broker-authoritative decision pipeline.

This is an orchestration contract, not a deployed AI/news-provider integration. Model adapters must still supply real, source-backed AgentEvidence, timeframe evidence, and scheduled events. Missing or unqualified inputs remain WAIT/SAFE_HOLD.

## Decision outcomes

| Outcome | Meaning |
|---|---|
| `WAIT` | Conditions such as closed broker session, unresolved setup, MTF conflict, or event caution do not justify entry now. |
| `SAFE_HOLD` | Required data, identity, policy, cost, or audit evidence is missing/uncertain. |
| `REJECT` | A known policy or economic gate rejects the candidate. |
| `ELIGIBLE_FOR_DEMO_REVIEW` | All code-level gates passed and trace was persisted; review-only, not execution authorization. |

A missing trace recorder, failed trace persistence, or broken trace chain prevents Demo-review eligibility.

## Audit trace

The decision trace stores canonical input fingerprint, account/policy/code identity, model versions, decision timestamp, market-data and OHLC quality reports, scenario/MTF/event outcomes, reason codes, full risk/cost evidence, approved volume, deterministic decision ID, and trace hash.

SQLite persistence uses WAL and FULL synchronous mode, idempotent decision IDs, append-only triggers blocking UPDATE/DELETE, and a hash chain bound to account login and decision ID. Runtime verifies the chain at startup and before candidate evaluation. This is tamper-evident local evidence, not a substitute for external backups or a protected signing service.

## Automated evidence

On code SHA `5a6ee9d872fbc1e93afaf820b90c563c2d086a97`:

- CI #427: 361 tests passed; Ruff formatting/lint and Mypy passed; distributions and Cloud Core container build passed.
- Empty PostgreSQL migration rebuild passed.
- Package Check #427 passed.
- Security #427 passed (secret scan and dependency audit).

## Remaining Stage B blockers

1. Collect and review actual broker cost/commission/swap/slippage/latency data per exact account server, symbol, and account currency; build the local pinned registry. No fabricated values may be used.
2. Qualify the broker session calendar, including broker-server DST and holiday behavior; no weekend/session inference is permitted.
3. Connect actual AI school/model adapters and qualified news/event providers. The runtime orchestration contract exists, but provider fetch, retries, source licensing, source IDs, freshness, and failure/recovery handling are not yet proven end-to-end.
4. Add complete runtime happy-path and adversarial integration tests with real-shaped evidence, then qualify Windows/MT5 on the owner's device.
5. Run broker-data Walk-Forward and Out-of-Sample tests only after real historical data is available.
6. Keep READ_ONLY until all independent Demo qualification gates and explicit approval are completed.

## Explicit non-claims

- CI success does not prove MT5 connectivity, broker session accuracy, or broker execution.
- Synthetic/unit fixtures do not constitute real broker-data WFO/OOS evidence.
- No profitability, win-rate, or return guarantee is claimed.
- No production migration, Cloud Core deployment, paid resource, Demo order, or Live order was activated.
