# Risk Authority — policy boundary

Risk Authority is deterministic and must not import or call model gateway/orchestration code.

Required future controls: per-trade risk, daily loss, drawdown, portfolio exposure, currency concentration/correlation, margin, spread, volatility/news restrictions, symbol capability constraints, circuit breakers and kill switch.

## Fail-closed rules
- Unknown account/equity/margin/specification: reject or SAFE_HOLD.
- Invalid/stale market data: no new entry.
- Missing/invalid stop loss: reject.
- Position size must use broker symbol specifications and decimal-safe arithmetic.
- AI confidence never overrides a hard risk limit.
- Kill Switch blocks new entries; it does not automatically close every position unless a separately tested policy explicitly says so.

No numeric live limits are set in this foundation phase.
