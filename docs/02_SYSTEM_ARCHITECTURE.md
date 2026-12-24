# System Architecture

## Hybrid components

### Cloud Core
Market-data gateways; normalization and quality; news/macro; market context and regime; model gateway and agent orchestration; scenarios and strategy selection; research; policy distribution; analytics and observability.

### Windows Agent
Agent Host; MT5 adapter; local policy cache; durable event journal; local deterministic risk gate; position manager; execution state machine; reconciliation; connectivity supervisor; health monitor; notifications.

### Operator Console
Health and connectivity; account/exposure/positions; scenarios and evidence; execution and audit history; policy versions; Pause Entries and Kill Switch.

## Trust boundaries
- LLMs never connect directly to MT5 and cannot authorize their own orders.
- Cloud instructions are authenticated, versioned, bounded by expiry and validated locally.
- Broker state is authoritative for execution.
- Local journal records local events but does not replace broker truth.
- External news/web content is untrusted data, not system instructions.

## Platform adapter decision
Prefer documented native/API integration where supported. Windows UI automation is supplementary. The exact MT5 Python API versus MQL5 bridge choice remains open pending compatibility and failure-mode testing.
