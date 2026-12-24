# Security Architecture

## Secrets and identity
Broker credentials remain in the local terminal/Windows credential store.
Never log credentials, tokens or full account identifiers. Cloud credentials
use a dedicated secret manager. Least privilege applies to GitHub, hosts and
service accounts.

## Trust boundaries
LLM and external content are untrusted. No model receives broker execution
credentials. Cloud policies must be authenticated, signed, versioned, expiry
bounded and protected against replay before local use.

## Runtime controls
TLS with certificate verification, allowlisted endpoints/symbols, bounded
timeouts, rate limits, circuit breakers, secure file permissions and audited
operator actions. Signed agent updates and rollback are required before
production deployment.

## Build controls
Secret scanning, dependency audit, pinned/reviewed actions, reproducible
build artifacts, SBOM and release provenance. CI may package artifacts but
must never enable or deploy live trading.
