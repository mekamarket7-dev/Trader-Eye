# Workflow Design

This document is the operational workflow contract. Diagrams describe intended behavior; they do not claim implementation.

## 1. Startup and readiness

```mermaid
flowchart TD
 A[Windows starts] --> B[Agent Host starts]
 B --> C[Load config and secrets securely]
 C --> D[Load and validate cached policy]
 D --> E[Connect to MT5]
 E --> F[Read account, symbols, orders and positions]
 F --> G[Reconcile broker state with local journal]
 G --> H{Health, policy and reconciliation pass?}
 H -- No --> I[SAFE_HOLD; alert; no new entries]
 H -- Yes --> J[READ_ONLY ready]
 J --> K{Explicitly approved operating mode?}
 K -- No --> L[Remain READ_ONLY]
 K -- Yes --> M[Enable only approved capabilities]
```

Invariant: no new entry before health, policy validation and reconciliation pass.

## 2. Market-to-decision workflow

```mermaid
flowchart TD
 A[MT5 quotes and symbol specifications] --> B[Normalize UTC, symbol and session]
 C[News and macro sources] --> B
 B --> D{Data quality and freshness pass?}
 D -- No --> W[WAIT / NO TRADE]
 D -- Yes --> E[Build market context]
 E --> F[Classify market regime]
 F --> G[Route suitable analysis schools]
 G --> H[Collect evidence and counter-evidence]
 H --> I{Evidence sufficient and conflicts resolved?}
 I -- No --> W
 I -- Yes --> J[Build bullish, bearish and neutral scenarios]
 J --> K[Select validated strategy]
 K --> L[Deterministic Risk Authority]
 L --> M{Risk approved?}
 M -- No --> W
 M -- Yes --> N[Execution Supervisor]
 N --> O[Submit once; verify with broker]
 O --> P{Execution state known?}
 P -- No --> Q[Freeze retries; reconcile]
 P -- Yes --> R[Position management]
 R --> S[Audit, costs, outcome and research]
```

## 3. Cloud disconnection
1. Detect heartbeat loss independently from MT5 health.
2. Enter CLOUD_DISCONNECTED and block new entries.
3. Continue only explicitly permitted local management with a valid, unexpired policy and healthy MT5/broker connection.
4. Persist local events and alert operator.
5. On recovery, read broker state and reconcile before resuming.

## 4. Unknown execution outcome
1. Persist SUBMISSION_UNKNOWN and correlation/idempotency identifiers.
2. Do not submit the intent again.
3. Query broker orders, positions and deals.
4. Match broker identifiers and constrained symbol/volume/time evidence.
5. Resolve confirmed, rejected or unresolved.
6. Unresolved means SAFE_HOLD and operator intervention.

## 5. Shutdown and restart
Block new entries first; do not close positions merely because the app shuts down; flush journal; restart through health checks and broker reconciliation.

## 6. Operator workflow
Pause Entries; Read-only; inspect health and policy; inspect positions and audit; resume only after reconciliation; Kill Switch; explicit confirmation for manual position actions.

## 7. CI workflow

```mermaid
flowchart LR
 A[Commit to main] --> B[Lint and format]
 B --> C[Type and unit tests]
 C --> D[Secret and dependency checks]
 D --> E{All gates pass?}
 E -- No --> F[Stop and fix]
 E -- Yes --> G[Auditable build artifact]
 G --> H[Manual release approval]
 H --> I[Demo deployment only]
```

CI must never enable live trading or deploy live trading credentials.
