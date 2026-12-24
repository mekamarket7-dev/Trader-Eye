# Risk Authority — deterministic policy boundary

Risk Authority is deterministic, local-capable and independent of all model-gateway,
orchestration and analysis-school packages. Models may submit a proposal; they cannot
alter policy, calculate their own approval, or invoke a broker operation.

## Implemented policy controls

- Immutable, validated policy model with account/server binding and monotonically increasing version.
- HMAC-SHA256 authenticated policy envelope; canonical JSON serialization.
- Atomic local policy-cache replacement and signature verification on every load.
- Expiry enforcement and rollback/duplicate-version rejection.
- Kill switch, allowed-symbol list, per-trade risk fraction, daily-loss and drawdown
  thresholds, spread ceiling, open-position count and margin-utilization ceiling.
- Decimal arithmetic and broker SymbolSpec tick/volume increments for sizing.
- Fail-closed rejection codes; no broker or network side effects in the assessment function.

## Operational requirements

The signing key is never stored in Git or beside the cache. Production provisioning must
use Windows Credential Manager or an equivalent OS-protected secret store; environment
variables are acceptable only for controlled development. Key rotation requires an
explicit key identifier and overlap procedure before production rollout.

The HMAC authenticates integrity, not publisher identity if an attacker can obtain the
secret. Protecting the signing key and local Windows account is therefore mandatory.
A local cache is not a substitute for broker-side SL/TP.

## Fail-closed rules

- Missing, invalid, expired, account-mismatched or rolled-back policy => SAFE_HOLD.
- Unknown equity, margin, symbol tick value or stale market data => no new entry.
- Missing/invalid stop loss => reject.
- AI confidence never overrides a hard risk limit.
- Kill Switch blocks new entries; it does not automatically close positions.
- This implementation does not send, modify or close broker orders.

## Qualification still required

Daily loss and drawdown fractions are evaluated from trusted, externally maintained
account-period metrics; this package accepts those measured values but does not yet
compute the authoritative trading-day baseline or peak-equity ledger. Margin per lot
must be supplied by a broker-validated calculator before this assessment can be enabled
for Demo execution. No live numeric policy is approved by this document.
