# Elliott and Wyckoff Candidate Engines

## Elliott Wave
The first Elliott implementation is limited to six confirmed alternating pivots and three hard invalidation rules: wave 2 cannot exceed the wave-1 origin, wave 3 cannot be the shortest of waves 1/3/5, and wave 4 cannot overlap wave 1 territory. A single valid count is marked PROVISIONAL, multiple counts produce AMBIGUOUS and WAIT, and no valid count produces WAIT_NO_VALID_COUNT. Confidence is not calibrated; no order or directional trade instruction is emitted.

Corrective ABC structures, diagonals, higher-degree nesting and a full alternative-count tree are not inferred. They remain explicit limitations rather than guessed labels.

## Wyckoff
The first Wyckoff engine detects rule-defined Spring, Upthrust, Sign of Strength, Sign of Weakness and subsequent test candidates using prior rolling ranges, explicit price-unit tolerance and ATR expansion. The range classification is only TRADING_RANGE_CANDIDATE or NO_CLEAR_TRADING_RANGE. It does not infer accumulation/distribution phase or institutional intent from OHLC alone.

Tick volume remains broker-provided activity data, not centralized exchange volume. All events are context only.
