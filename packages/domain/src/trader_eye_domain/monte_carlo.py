"""Deterministic trade-outcome bootstrap for backtest robustness diagnostics."""
from __future__ import annotations

import random
from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence


@dataclass(frozen=True, slots=True)
class MonteCarloReport:
    simulations: int
    trades_per_path: int
    seed: int
    percentile_5_terminal_pnl: Decimal
    median_terminal_pnl: Decimal
    percentile_95_max_drawdown: Decimal
    probability_of_loss: Decimal
    method: str
    limitations: tuple[str, ...]


def _percentile(values: Sequence[Decimal], quantile: Decimal) -> Decimal:
    ordered = sorted(values)
    index = int((Decimal(len(ordered) - 1) * quantile).to_integral_value())
    return ordered[index]


def bootstrap_trade_outcomes(
    net_trade_pnls: Sequence[Decimal],
    *,
    simulations: int = 2000,
    trades_per_path: int | None = None,
    seed: int = 42,
) -> MonteCarloReport:
    if len(net_trade_pnls) < 2:
        raise ValueError("at least two closed trade outcomes are required")
    if any(not value.is_finite() for value in net_trade_pnls):
        raise ValueError("trade outcomes must be finite")
    if type(simulations) is not int or not 100 <= simulations <= 100_000:
        raise ValueError("simulations must be between 100 and 100000")
    path_length = trades_per_path if trades_per_path is not None else len(net_trade_pnls)
    if type(path_length) is not int or path_length < 1:
        raise ValueError("trades_per_path must be a positive integer")
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    rng = random.Random(seed)
    terminal: list[Decimal] = []
    drawdowns: list[Decimal] = []
    losses = 0
    for _ in range(simulations):
        path = [rng.choice(net_trade_pnls) for _ in range(path_length)]
        equity = peak = max_drawdown = Decimal("0")
        for pnl in path:
            equity += pnl
            peak = max(peak, equity)
            max_drawdown = max(max_drawdown, peak - equity)
        terminal.append(equity)
        drawdowns.append(max_drawdown)
        if equity <= 0:
            losses += 1
    return MonteCarloReport(
        simulations, path_length, seed,
        _percentile(terminal, Decimal("0.05")),
        _percentile(terminal, Decimal("0.50")),
        _percentile(drawdowns, Decimal("0.95")),
        Decimal(losses) / Decimal(simulations),
        "IID_TRADE_OUTCOME_BOOTSTRAP",
        ("ASSUMES_IID_TRADE_OUTCOMES_AND_DESTROYS_SERIAL_DEPENDENCE",
         "DOES_NOT_MODEL_REGIME_CHANGES_OR_PARAMETER_OVERFITTING",
         "USES_ALREADY_COST_ADJUSTED_NET_TRADE_PNL",
         "NOT_A_GUARANTEE_OR_LIVE_RISK_FORECAST"),
    )
