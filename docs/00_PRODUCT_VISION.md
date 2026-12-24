# Trader Eye — Product Vision

Trader Eye is a hybrid, risk-first trading platform: Cloud Core provides market intelligence and research; the Windows Agent maintains local broker connectivity, policy enforcement, journaling, position supervision and reconciliation; the Operator Console provides visibility and explicit control.

The first objective is to prove operational correctness and capital-protection behavior in read-only and demo environments. Trading performance must be demonstrated after realistic costs and across out-of-sample and forward tests. Commercial release is a separate later decision.

## Non-negotiable boundaries

- MT5/broker state is authoritative for actual orders, positions and deals.
- AI proposes; deterministic Risk Authority approves or rejects.
- WAIT / NO TRADE is a valid outcome.
- Unknown execution state is reconciled before any retry.
- No live trading without explicit owner approval and completed acceptance gates.
