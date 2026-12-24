# Test Plan

## Foundation
- Install package on Python 3.11.
- Ruff lint and format checks.
- Mypy strict check.
- Unit tests.
- Verify READ_ONLY default and order submission disabled.
- Verify risk rejection and safe-hold require reason codes.

## P0 resilience tests (later phase)
- Cloud loss blocks entries.
- MT5/broker loss prevents false management claims.
- Unknown submission never triggers automatic retry.
- Restart reconciles broker state before readiness.
- Manual broker-side changes are detected.
- Stale data blocks new entries.
- AI cannot bypass risk limits.
- Corrupt/expired policy fails closed.

No P0 test is marked passed until automated test output or reproducible operational evidence is attached.
