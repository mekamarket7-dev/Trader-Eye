# Multi-Timeframe, News-Risk and Scalping Cost Gates

## Multi-timeframe
Evidence must be fresh, UTC-normalized, READY and unique per timeframe. Conflicting bullish and bearish evidence yields WAIT_CONFLICT; missing or stale frames yield WAIT. ALIGNED requires at least two directional timeframes and no neutral frame. There is no majority voting and the report remains context, not an order.

## Scheduled event risk
The event gate requires a qualified feed identity, fresh fetch time, exact affected-symbol mapping and valid event timestamps/state. Missing, stale, future or unqualified feed data yields UNKNOWN and blocks new entries. High-impact events in the configured pre/post window yield BLACKOUT. No macro/news facts are fabricated or inferred from a missing calendar.

## Scalping cost model
The cost gate requires spread, commission, slippage, swap, quote age, latency, session state, event-risk state and broker tick-value semantics in the account currency. It calculates round-turn costs, gross stop risk/reward and net reward-to-risk. Missing cost or execution inputs, stale quotes, wide spreads, excessive latency, closed sessions, news blackout, invalid stop geometry or insufficient net reward-to-risk reject the candidate.

Commission and swap are not converted between currencies; currency mismatch fails closed. The model is an estimate and requires broker-specific calibration. It never submits, modifies or closes an order.
