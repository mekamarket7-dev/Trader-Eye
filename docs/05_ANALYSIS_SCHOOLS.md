# Analysis Schools

## Shared result schema
Every school returns school_id/version, symbol/timeframe, input timestamps and
quality, applicable regimes, direction or neutral, evidence, counter-evidence,
trigger, invalidation, expiry, limitations and confidence calibration status.
No school may send or modify broker orders.

## Initial delivery order
1. Price Action / Market Structure: confirmed pivots, HH/HL and LH/LL, BOS,
   CHoCH, support/resistance and retests. Pivot confirmation must avoid look-ahead.
2. Technical / Volatility: ATR, moving averages, RSI and ADX only where useful;
   correlated indicators count as one evidence family, not independent votes.
3. Fibonacci: deterministic swing anchors and retracement/extension levels;
   levels are context, never standalone trade signals.

## Later, data-dependent schools
SMC/Liquidity, Elliott, Wyckoff and Profile/TPO require explicit definitions,
counter-hypotheses and reproducible tests. Profile/TPO must identify session
template and timezone. Order Flow, Footprint and Delta remain unavailable
unless the selected feed supplies suitable bid/ask volume data.

## Evidence independence
Group correlated evidence into Structure, Momentum, Volatility, Liquidity,
Profile, Macro/News and Execution families. Do not use majority voting.
Unresolved material disagreement results in WAIT_CONFLICT.
