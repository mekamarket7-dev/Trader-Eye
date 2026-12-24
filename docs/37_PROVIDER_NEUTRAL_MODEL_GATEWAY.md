# Provider-Neutral AI Model Gateway

The Cloud Core model gateway supports configured HTTPS OpenAI-compatible JSON-mode providers. Provider endpoint, model, token rates, timeout and secret environment-variable name are explicit configuration. API keys are read at call time through environment or mounted secret-file references; they are never stored in SQLite or Git.

## Controls
- HTTPS-only endpoint validation, redirect refusal, bounded request/response sizes and request timeout.
- JSON-mode response parsing with required-key validation; malformed output is rejected rather than repaired.
- Static system policy treats market/news/broker payloads as untrusted data and prohibits order execution or risk-policy changes.
- Provider fallback is bounded by configured provider order.
- SQLite WAL/FULL spend ledger reserves estimated call cost before network dispatch and settles actual usage after a valid response. A timeout or ambiguous provider failure leaves the reservation charged conservatively.
- Daily session budget, maximum call count, per-call cost limit, maximum output tokens and token-cost rates are explicit.
- Prompts, API keys and response bodies are not written to the usage ledger or application logs.

## Not yet operationally qualified
No provider endpoint or API secret is configured by this code commit. Operators must provision a supported provider, model, pricing, secret file/environment, persistent usage-ledger volume and privacy policy. Real-provider contract tests and latency/cost qualification are required before enabling specialist model calls. Model output is evidence only and must pass the deterministic AgentEvidence and scenario synthesis validators.
