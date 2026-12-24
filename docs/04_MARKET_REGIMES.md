# Market Regime Engine

## Canonical labels
TRENDING_UP, TRENDING_DOWN, RANGE, BREAKOUT_ATTEMPT, HIGH_VOLATILITY,
LOW_VOLATILITY, TRANSITION, NEWS_DRIVEN, ILLIQUID_OR_WIDE_SPREAD, UNCERTAIN.

## Inputs
Closed-bar OHLC, quote freshness, spread, symbol/session metadata, ATR and
relative volatility, directional structure, range compression/expansion,
failed breakouts and validated event-risk state. Tick volume is source-labelled
and must never be represented as global FX traded volume.

## Output contract
Each classification must include symbol, timeframe, observation time UTC,
valid-until time, label, calibrated confidence status, evidence, alternatives,
input quality flags and classifier version. Missing critical inputs produce
UNCERTAIN rather than an inferred label.

## Stability
Use explicit hysteresis and minimum persistence to avoid regime flapping.
The classifier must not inspect future bars. Regime changes invalidate
incompatible scenarios and trigger re-evaluation; they do not themselves
create orders.

## Acceptance
Replay fixtures must reproduce the same result for the same version and inputs.
Test gaps, spread spikes, event windows, DST/session boundaries, transitions
and ambiguous regimes. UNCERTAIN must route to WAIT.
