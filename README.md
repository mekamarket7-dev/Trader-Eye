# Trader Eye

Trader Eye is a risk-first hybrid trading system. Its first objective is to prove safe, observable and repeatable operation in a demo environment—not to promise returns.

## Current status

- Repository foundation: in progress.
- Cloud Core: not implemented.
- Windows Agent / MT5 adapter: not implemented.
- Operator Console: not implemented.
- Operating mode: READ_ONLY.
- Order submission: disabled by default.
- Live trading: prohibited until separately approved acceptance gates pass.

## Safety principles

1. Broker/MT5 is authoritative for actual orders, positions and deals.
2. AI output is advisory and cannot bypass deterministic Risk Authority.
3. Unknown execution outcomes must be reconciled before retrying.
4. Invalid, stale or conflicting critical data blocks new entries.
5. Cloud disconnection blocks new entries; local management is allowed only under a valid cached policy and healthy broker connection.
6. A source file existing is not proof that a feature works; every acceptance claim needs test evidence.

## Development

Requires Python 3.11+.

```bash
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
pytest
```

See `docs/` for architecture, workflow design, phase gates and decision records.
