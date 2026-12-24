# Data Contracts — initial rules

- All event timestamps are timezone-aware UTC; preserve source/venue timestamps separately.
- Financial values, prices, volume and money calculations must use decimal-safe representations.
- Every event has an ID, event type, schema version, source and correlation ID.
- Every order intent must have a unique idempotency key.
- Scope trading records by venue and account.
- Preserve source, freshness, quality and provenance for market data.
- Do not infer centralized forex volume from broker tick volume.
- Missing required fields or stale data must fail closed.
