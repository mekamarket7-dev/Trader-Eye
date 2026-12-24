# Cloud OHLC Synchronization

The Windows Agent keeps its canonical closed MT5 bars in its local SQLite WAL store. When Cloud Core is configured, it sends historical bars in bounded, HMAC-signed batches to `POST /internal/v1/mt5/bars`.

## Contract and controls

- The request is signed over the exact raw JSON body and uses the same durable monotonic per-agent sequence as broker snapshots.
- Cloud Core verifies HMAC, nonce format, timestamp window, body size and sequence before accepting data. The agent identity is bound to the exact broker login, server and deposit currency.
- The server independently resolves the registered broker account. It never trusts an account UUID supplied by the client.
- Only closed, UTC-normalized OHLC bars are accepted. Forming bars, duplicate identities within a batch, unknown fields and invalid OHLC values are rejected.
- Batches are limited to 5,000 bars and 2 MB. The Windows sender uses a durable per-agent/symbol/timeframe cursor and advances it only after a successful HTTP acknowledgement. An ambiguous timeout leaves the cursor unchanged; a retry is idempotent at the database.
- The existing `trader_eye.market_bars` table is extended with nullable `account_id` to preserve legacy rows that cannot be mapped with certainty. New writes require an authenticated account mapping and use account/source/series/open-time identity.
- The backend role receives SELECT and INSERT only, protected by RLS. It receives no UPDATE or DELETE on market bars.
- Tick volume and real volume are stored as broker-reported fields. They are not represented as centralized FX volume or true bid/ask order flow.

## Operational boundary

The migration is repository code only until an operator applies it to the target Supabase database. Cloud OHLC ingestion is not operationally qualified until the migration is applied, runtime credentials are provisioned outside Git, an authenticated write/read and replay test succeeds against the deployed Cloud Core, and Windows Agent delivery is exercised against the intended MT5 demo account.
