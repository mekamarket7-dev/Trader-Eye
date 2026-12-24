# Market Data Quality Gate

## Purpose

The Windows Agent must not pass a recently fetched but stale market tick into risk calculations. This gate validates both local capture time and the broker/source timestamp, checks symbol identity, and verifies that the symbol specification used to interpret spread is present and fresh.

The implementation lives in `packages/risk-engine/src/trader_eye_risk/market_data_quality.py`. It is deterministic, dependency-free, and has no broker/network side effects.

## Validation contract

For every required watchlist, open-position, and active-order symbol:

- A quote and matching symbol specification must exist.
- Mapping key, quote symbol, and specification symbol must agree.
- Quote capture time must be UTC-aware and within the configured age.
- MT5 source time (`time_msc`) is checked independently; stale cached ticks and materially future timestamps are rejected.
- Symbol specification must be fresh.
- Spread is measured in the instrument's actual `point` units. The signed policy's `max_spread_points` is applied when a valid policy is loaded. No universal pip size or spread threshold is invented.
- Missing or invalid evidence produces explicit reason codes and a REJECTED report.

The Windows Agent attaches the report to each snapshot and the append-only local journal. When a signed policy is available, any rejected market-data report forces the account risk state to SAFE_HOLD before it can be considered READY.

## Operational behavior

This is a fail-closed quality gate, not a market-data feed or a trading signal. It does not claim centralized FX volume, order flow, liquidity depth, or tick completeness. It does not replace broker-specific validation of tick-value, contract, or execution semantics.

Current defaults are conservative engineering freshness limits (quote capture 5 seconds, source tick 10 seconds, future source skew 2 seconds, symbol specification 300 seconds). They are function parameters and must be qualified against the connected broker and asset classes before demo acceptance. The spread limit comes from the signed account policy.

## Verification

Unit coverage is in `tests/unit/test_market_data_quality.py`, including missing data, stale/future source timestamps, stale capture/specification, symbol identity, spread limits, invalid policy inputs, and duplicate required symbols. Runtime integration coverage verifies that the report is included in snapshots and that its audit event is appended to the local journal.

Passing these tests does not prove that the owner's MT5 terminal or broker feed has been qualified. That remains a required Windows/Demo acceptance activity.
