# Analysis Routing and Evidence-First Scenario Synthesis

## Regime routing
The router selects analysis schools by detected market regime and available data capabilities. It never substitutes a missing source with a proxy. True Volume Profile requires per-price volume; Order Flow requires qualified bid/ask volume; Macro and News require qualified feeds; Scalping requires a complete cost input set. An unavailable school is listed explicitly.

The router separates analysis permission from entry permission. Entry requires a READY risk state, a CLEAR event-risk gate and a ready cost gate. An uncertain regime or missing OHLC data prevents directional analysis.

## Agent evidence protocol
Each specialist output carries agent and school identity, model version, regime fit, source-quality class, UTC timestamp/freshness, source IDs, explicit evidence, counter-evidence, invalidation and limitations. Uncalibrated agents cannot provide a numeric confidence.

## Scenario synthesis
The synthesizer does not count votes. It rejects stale/future data, missing required schools, low-quality evidence, neutral evidence mixed with a directional thesis, opposing directional evidence and multiple agents that share the same independence group. A candidate requires at least two independent evidence groups and remains CONTEXT_ONLY; no probability or trade order is generated.

## Model-provider boundary
This commit defines the provider-neutral evidence contract and scenario policy. It does not connect an external LLM provider or contain API credentials. Provider credentials and deployment configuration must be provisioned securely before model calls can be qualified.
