# Deterministic Backtest and Walk-Forward Evaluation

The OHLC backtester uses closed bars and enters only at the next bar open after a signal-bar close. It validates stop/target geometry at the actual next open, models adverse gaps through stops at the opening price, and resolves same-bar stop/target ambiguity conservatively by assuming the stop is hit first.

Round-turn spread, commission, two-sided slippage and configured per-trade swap are deducted in account currency using the supplied broker tick-size/tick-value specification. Positions still open at the end of the dataset are marked OPEN_AT_END and excluded from closed-trade performance metrics.

Walk-forward folds use chronological expanding training windows and disjoint forward test windows (step size cannot be shorter than the test window). A fresh strategy instance is created per fold, fitted only on that fold's training slice, and asked to generate signals only for the forward test slice. Promotion checks are policy-driven and can only return ELIGIBLE_FOR_DEMO_REVIEW; they never promote a strategy to live trading.

## Known simulation limits

This is an OHLC-bar simulator, not a tick-level execution simulator. It does not model partial fills, queue position, variable intrabar spread, broker rejection, margin calls, financing schedules by rollover, latency-dependent slippage, or order-book liquidity. Same-bar stop-first handling is deliberately conservative but cannot reconstruct the actual intrabar path. Broker-specific cost calibration and tick-level replay remain required before demo qualification.
