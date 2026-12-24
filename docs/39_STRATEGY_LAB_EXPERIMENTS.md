# Strategy Lab: Experiment Registry and Monte Carlo

## Experiment registry
The SQLite WAL/FULL registry is append-only. Every run binds strategy ID/version, immutable dataset fingerprint, configuration hash, source commit, artifact hash, UTC start/end, promotion decision and metrics. Repeating the same run ID with the same record is idempotent; reusing it with changed content raises an integrity conflict. There is no update/delete API.

## Trade-outcome bootstrap
The Monte Carlo helper resamples already cost-adjusted closed-trade PnL with a deterministic seed and reports terminal PnL tails, drawdown tails and probability of non-positive outcome. It is an IID trade bootstrap, not a market-path simulation; it destroys serial dependence and does not model regime shifts, changing costs or parameter overfit.

## Promotion boundary
Walk-forward promotion can only return ELIGIBLE_FOR_DEMO_REVIEW. Neither the registry nor bootstrap enables demo/live execution. A strategy still requires broker-specific tick replay, out-of-sample and walk-forward evidence, cost calibration, operational resilience and owner approval.
