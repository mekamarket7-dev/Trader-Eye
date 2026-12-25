# OHLC Market History, Replay and Analysis

## Data path

The Windows Agent requests closed OHLC bars from the read-only MT5 adapter using 'copy_rates_range'. Supported timeframes are M1, M5, M15, M30, H1, H4 and D1. The currently forming candle is excluded. Each bar retains broker symbol, timeframe, UTC open time, OHLC, tick volume, broker-reported spread points, real volume and capture time.

The adapter treats None from MT5 as an API failure, not as an empty market. Bars are validated before storage. SQLite uses WAL and FULL synchronous mode, account-scoped keys, a unique series/time key and immutable payload hashes. A conflicting revision of a previously stored closed bar is surfaced as an error rather than silently overwritten. The fetch window overlaps the latest stored bar so a broker revision of the most recent candle is detectable. Capture time is observation metadata and is excluded from the immutable content fingerprint; changed OHLC/spread/volume still raises a conflict.

## Analysis quality gate

Before price-action, technical-indicator or regime analysis is computed, the runtime
passes the stored series through `evaluate_bar_series_quality`. The gate checks
symbol/timeframe consistency, strict chronological order, duplicate timestamps,
closed-bar status and latest-bar age. The runtime currently uses a latest-bar
freshness ceiling of two timeframe intervals (minimum 60 seconds). A rejected
series is marked `QUALITY_REJECTED`; all downstream analysis components are
marked `DATA_QUALITY_REJECTED` and no indicator or regime report is emitted.

The runtime supplies the timestamps actually present in storage as the expected
set. This validates ordering and identity but does not prove that no bars are
missing. Replay separately reports unclassified gaps. A broker/session calendar
must be connected before gaps can be classified as missing market data rather
than weekends, holidays or broker session breaks. The freshness ceiling is an
engineering guard, not a broker-qualified session policy; it can intentionally
suppress analysis when the market is closed.

## Replay contract

'replay_bars' requires a single symbol/timeframe, strict chronological order, unique timestamps and timeframe-aligned intervals. It emits frames with only prior bars plus the current bar; no future bar is exposed to a decision frame. Missing intervals are reported as 'UNCLASSIFIED_SESSION_GAP'. They are not automatically labelled data loss because weekends, holidays and broker session breaks require a broker-specific calendar.

## Analysis modules

- 'price_action.py': confirmed swing highs/lows only appear after the configured right-side confirmation bars. It reports HH/HL or LH/LL structure and BOS/CHoCH-style close breaks. A swing is timestamped at the close of its final right-side confirmation bar, not that bar's open.
- 'technical.py': RSI, MACD, ATR, Bollinger Bands and Stochastic from closed OHLC. Indicator periods are explicit and insufficient history is reported.
- 'regime.py': trend/range/breakout/high-volatility/transition/uncertain classification using Wilder-smoothed ADX, efficiency ratio, ATR fraction and ATR expansion. Thresholds are explicit and must be calibrated per instrument/timeframe; the engine is 'NOT_CONFIGURED' when no series calibration is supplied. Runtime snapshots include these analysis reports; no calibration is silently invented.

## Windows configuration

- 'TRADER_EYE_BAR_TIMEFRAMES=M5,M15,H1'
- 'TRADER_EYE_BAR_HISTORY_DAYS=30' (allowed range 1..365)
- 'TRADER_EYE_BAR_HISTORY_DB=runtime/ohlc-bars.sqlite3'
- 'TRADER_EYE_REGIME_THRESHOLDS_JSON' is an optional JSON object keyed by series such as 'EURUSD:M5'. Each entry requires 'lookback', 'minimum_bars', 'trending_adx', 'ranging_adx', 'trending_efficiency', 'high_volatility_atr_fraction' and 'breakout_atr_expansion_ratio'. Do not reuse thresholds blindly across symbols or timeframes.

## Known boundaries

- FX tick volume is broker tick activity, not centralized traded volume.
- 'real_volume=0' is retained as supplied; it is not fabricated.
- No bid/ask tick history or true footprint/delta/order-flow feed is claimed.
- OHLC bars and analysis reports are currently stored in the Windows Agent's local SQLite store and audit journal. The Cloud Core snapshot contract does not yet ingest the OHLC series; cloud synchronization and its schema/API extension remain open.
- No broker calendar is wired; gaps remain unclassified.
- No actual Windows terminal/broker feed qualification has been performed in this change. CI tests use deterministic fixtures only.
- No order submission, modification or closure is enabled. Market analysis is not a trade authorization.
