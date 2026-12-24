# Strategy Lab

## Isolation
Research and backtesting run on immutable historical datasets and cannot
import the broker execution adapter or write to a trading account.

## Validation pipeline
Dataset provenance -> deterministic feature build -> time-ordered
train/validation/test split -> realistic spread/commission/swap/slippage model
-> parameter sensitivity -> out-of-sample -> walk-forward -> regime/session
breakdown -> demo forward observation -> signed strategy approval record.

## Bias controls
Prevent look-ahead, leakage, survivorship bias where relevant, data snooping
and repeated test-set tuning. Include delisted/changed symbol metadata where
available. Preserve the exact data, code, parameters, costs and random seeds.

## Promotion states
RESEARCH -> VALIDATION_PENDING -> VALIDATED -> DEMO_APPROVED -> RETIRED.
Promotion requires predeclared thresholds, minimum sample requirements,
drawdown and expectancy after costs. A strategy cannot promote itself and
cannot alter a live configuration. Win rate alone is insufficient.
