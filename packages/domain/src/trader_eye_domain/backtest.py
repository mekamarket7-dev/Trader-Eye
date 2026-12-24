"""Deterministic OHLC backtesting and chronological walk-forward evaluation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable, Protocol, Sequence

from trader_eye_domain.market_data import OHLCBar


@dataclass(frozen=True, slots=True)
class BacktestSignal:
    signal_id: str
    strategy_id: str
    strategy_version: str
    symbol: str
    timeframe: str
    signal_time_utc: datetime
    direction: str
    stop_price: Decimal
    target_price: Decimal
    volume_lots: Decimal


@dataclass(frozen=True, slots=True)
class BacktestCostProfile:
    account_currency: str
    point_size: Decimal
    tick_size: Decimal
    tick_value_loss_per_lot: Decimal
    spread_points: int
    commission_per_lot_round_turn: Decimal
    slippage_points_per_side: Decimal
    swap_cost_per_lot_total: Decimal

    def __post_init__(self) -> None:
        if not self.account_currency.strip():
            raise ValueError("account_currency is required")
        for name, value in (
            ("point_size", self.point_size),
            ("tick_size", self.tick_size),
            ("tick_value_loss_per_lot", self.tick_value_loss_per_lot),
        ):
            if not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        for name, value in (
            ("commission_per_lot_round_turn", self.commission_per_lot_round_turn),
            ("slippage_points_per_side", self.slippage_points_per_side),
            ("swap_cost_per_lot_total", self.swap_cost_per_lot_total),
        ):
            if not value.is_finite() or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if type(self.spread_points) is not int or self.spread_points < 0:
            raise ValueError("spread_points must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class BacktestTrade:
    signal_id: str
    strategy_id: str
    strategy_version: str
    direction: str
    entry_time_utc: datetime
    entry_price: Decimal
    exit_time_utc: datetime
    exit_price: Decimal
    exit_reason: str
    bars_held: int
    gross_pnl: Decimal
    total_cost: Decimal
    net_pnl: Decimal
    is_closed: bool
    same_bar_stop_target_ambiguity: bool


@dataclass(frozen=True, slots=True)
class BacktestSummary:
    signals_received: int
    rejected_signals: int
    closed_trades: int
    open_at_end: int
    wins: int
    losses: int
    win_rate: Decimal | None
    gross_pnl: Decimal
    total_cost: Decimal
    net_pnl: Decimal
    profit_factor: Decimal | None
    expectancy: Decimal | None
    max_drawdown: Decimal


@dataclass(frozen=True, slots=True)
class BacktestReport:
    trades: tuple[BacktestTrade, ...]
    rejected_signals: tuple[tuple[str, str], ...]
    summary: BacktestSummary


@dataclass(frozen=True, slots=True)
class WalkForwardFold:
    train_start_index: int
    train_end_index: int
    test_start_index: int
    test_end_index: int


@dataclass(frozen=True, slots=True)
class WalkForwardFoldReport:
    fold: WalkForwardFold
    backtest: BacktestReport


@dataclass(frozen=True, slots=True)
class WalkForwardReport:
    folds: tuple[WalkForwardFoldReport, ...]


class WalkForwardStrategy(Protocol):
    def fit(self, training_bars: Sequence[OHLCBar]) -> None: ...

    def generate_signals(self, test_bars: Sequence[OHLCBar]) -> Sequence[BacktestSignal]: ...


@dataclass(frozen=True, slots=True)
class PromotionPolicy:
    minimum_folds: int
    minimum_oos_trades: int
    minimum_profitable_fold_fraction: Decimal
    minimum_profit_factor: Decimal
    minimum_expectancy: Decimal
    maximum_drawdown: Decimal

    def __post_init__(self) -> None:
        if type(self.minimum_folds) is not int or self.minimum_folds < 1:
            raise ValueError("minimum_folds must be positive")
        if type(self.minimum_oos_trades) is not int or self.minimum_oos_trades < 1:
            raise ValueError("minimum_oos_trades must be positive")
        for name, value in (
            ("minimum_profitable_fold_fraction", self.minimum_profitable_fold_fraction),
            ("minimum_profit_factor", self.minimum_profit_factor),
            ("minimum_expectancy", self.minimum_expectancy),
            ("maximum_drawdown", self.maximum_drawdown),
        ):
            if not value.is_finite() or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if self.minimum_profitable_fold_fraction > 1:
            raise ValueError("minimum_profitable_fold_fraction cannot exceed one")


@dataclass(frozen=True, slots=True)
class PromotionAssessment:
    eligible_for_demo_review: bool
    reason_codes: tuple[str, ...]
    folds: int
    oos_trades: int
    profitable_fold_fraction: Decimal
    net_expectancy: Decimal | None
    profit_factor: Decimal | None
    maximum_observed_drawdown: Decimal
    decision: str


def _utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


def _pnl(
    direction: str,
    entry: Decimal,
    exit_price: Decimal,
    volume: Decimal,
    costs: BacktestCostProfile,
) -> tuple[Decimal, Decimal, Decimal]:
    sign = Decimal("1") if direction == "BUY" else Decimal("-1")
    gross = (
        (exit_price - entry) * sign / costs.tick_size
        * costs.tick_value_loss_per_lot * volume
    )
    value_per_point = (
        costs.tick_value_loss_per_lot * costs.point_size / costs.tick_size
    )
    spread = value_per_point * Decimal(costs.spread_points) * volume
    slippage = (
        value_per_point * costs.slippage_points_per_side
        * Decimal("2") * volume
    )
    commission = costs.commission_per_lot_round_turn * volume
    swap = costs.swap_cost_per_lot_total * volume
    total_cost = spread + slippage + commission + swap
    return gross, total_cost, gross - total_cost


def _exit_for_bar(
    direction: str,
    bar: OHLCBar,
    stop: Decimal,
    target: Decimal,
) -> tuple[Decimal, str, bool] | None:
    if direction == "BUY":
        if bar.open <= stop:
            return bar.open, "STOP_GAP", False
        if bar.open >= target:
            return target, "TARGET_GAP", False
        stop_hit, target_hit = bar.low <= stop, bar.high >= target
    else:
        if bar.open >= stop:
            return bar.open, "STOP_GAP", False
        if bar.open <= target:
            return target, "TARGET_GAP", False
        stop_hit, target_hit = bar.high >= stop, bar.low <= target
    if stop_hit and target_hit:
        return stop, "STOP_FIRST_SAME_BAR", True
    if stop_hit:
        return stop, "STOP", False
    if target_hit:
        return target, "TARGET", False
    return None


def run_bar_backtest(
    bars: Sequence[OHLCBar],
    signals: Sequence[BacktestSignal],
    *,
    costs: BacktestCostProfile,
) -> BacktestReport:
    if len(bars) < 2:
        raise ValueError("backtest requires at least two closed bars")
    first = bars[0]
    previous: datetime | None = None
    for bar in bars:
        if (bar.symbol, bar.timeframe) != (first.symbol, first.timeframe):
            raise ValueError("backtest bars must contain one symbol and timeframe")
        if previous is not None and bar.open_time_utc <= previous:
            raise ValueError("backtest bars must be strictly chronological")
        if not bar.is_closed_at_capture:
            raise ValueError("backtest requires closed bars")
        previous = bar.open_time_utc
    if len({signal.signal_id for signal in signals}) != len(signals):
        raise ValueError("backtest signal IDs must be unique")

    close_to_index = {bar.close_time_utc: index for index, bar in enumerate(bars[:-1])}
    trades: list[BacktestTrade] = []
    rejected: list[tuple[str, str]] = []
    last_exit_index = -1
    for signal in sorted(signals, key=lambda item: (item.signal_time_utc, item.signal_id)):
        _utc(signal.signal_time_utc, "signal_time_utc")
        if not signal.signal_id.strip() or not signal.strategy_id.strip() or not signal.strategy_version.strip():
            rejected.append((signal.signal_id, "SIGNAL_IDENTITY_INVALID"))
            continue
        if signal.symbol != first.symbol or signal.timeframe != first.timeframe:
            rejected.append((signal.signal_id, "SIGNAL_SERIES_MISMATCH"))
            continue
        source_index = close_to_index.get(signal.signal_time_utc)
        if source_index is None:
            rejected.append((signal.signal_id, "SIGNAL_TIME_NOT_ON_CLOSED_BAR"))
            continue
        entry_index = source_index + 1
        if entry_index <= last_exit_index:
            rejected.append((signal.signal_id, "POSITION_ALREADY_OPEN"))
            continue
        if (
            signal.direction not in {"BUY", "SELL"}
            or not signal.volume_lots.is_finite() or signal.volume_lots <= 0
            or not signal.stop_price.is_finite() or signal.stop_price <= 0
            or not signal.target_price.is_finite() or signal.target_price <= 0
        ):
            rejected.append((signal.signal_id, "SIGNAL_DIRECTION_PRICE_OR_VOLUME_INVALID"))
            continue
        entry_bar = bars[entry_index]
        entry = entry_bar.open
        valid_geometry = (
            signal.stop_price < entry < signal.target_price
            if signal.direction == "BUY"
            else signal.target_price < entry < signal.stop_price
        )
        if not valid_geometry:
            rejected.append((signal.signal_id, "STOP_TARGET_GEOMETRY_INVALID_AT_NEXT_OPEN"))
            continue

        exit_index: int | None = None
        exit_price: Decimal | None = None
        exit_reason = "OPEN_AT_END"
        ambiguous = False
        for index in range(entry_index, len(bars)):
            result = _exit_for_bar(
                signal.direction, bars[index], signal.stop_price, signal.target_price
            )
            if result is not None:
                exit_price, exit_reason, ambiguous = result
                exit_index = index
                break
        is_closed = exit_index is not None
        if exit_index is None:
            exit_index = len(bars) - 1
            exit_price = bars[-1].close
            gross, total_cost, net = _pnl(
                signal.direction, entry, exit_price, signal.volume_lots, costs
            )
            total_cost = Decimal("0")
            net = gross
            last_exit_index = len(bars) - 1
        else:
            assert exit_price is not None
            gross, total_cost, net = _pnl(
                signal.direction, entry, exit_price, signal.volume_lots, costs
            )
            last_exit_index = exit_index
        assert exit_price is not None
        trades.append(BacktestTrade(
            signal.signal_id, signal.strategy_id, signal.strategy_version,
            signal.direction, entry_bar.open_time_utc, entry,
            bars[exit_index].close_time_utc, exit_price, exit_reason,
            exit_index - entry_index + 1, gross, total_cost, net,
            is_closed, ambiguous,
        ))
    summary = _summarize(len(signals), len(rejected), trades)
    return BacktestReport(tuple(trades), tuple(rejected), summary)


def _summarize(
    signals_received: int,
    rejected_signals: int,
    trades: Sequence[BacktestTrade],
) -> BacktestSummary:
    closed = [trade for trade in trades if trade.is_closed]
    wins = [trade for trade in closed if trade.net_pnl > 0]
    losses = [trade for trade in closed if trade.net_pnl < 0]
    gross_pnl = sum((trade.gross_pnl for trade in closed), Decimal("0"))
    total_cost = sum((trade.total_cost for trade in closed), Decimal("0"))
    net_pnl = sum((trade.net_pnl for trade in closed), Decimal("0"))
    gross_profit = sum((trade.net_pnl for trade in wins), Decimal("0"))
    gross_loss = abs(sum((trade.net_pnl for trade in losses), Decimal("0")))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else None
    expectancy = net_pnl / Decimal(len(closed)) if closed else None
    equity = peak = drawdown = Decimal("0")
    for trade in closed:
        equity += trade.net_pnl
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return BacktestSummary(
        signals_received, rejected_signals, len(closed),
        sum(not trade.is_closed for trade in trades),
        len(wins), len(losses),
        Decimal(len(wins)) / Decimal(len(closed)) if closed else None,
        gross_pnl, total_cost, net_pnl, profit_factor, expectancy, drawdown,
    )


def generate_walk_forward_folds(
    *,
    total_bars: int,
    train_bars: int,
    test_bars: int,
    step_bars: int,
) -> tuple[WalkForwardFold, ...]:
    if (
        type(total_bars) is not int or type(train_bars) is not int
        or type(test_bars) is not int or type(step_bars) is not int
        or train_bars < 2 or test_bars < 1 or step_bars < test_bars
    ):
        raise ValueError(
            "walk-forward sizes must be positive and step_bars must be >= test_bars"
        )
    folds: list[WalkForwardFold] = []
    train_end = train_bars
    while train_end + test_bars <= total_bars:
        folds.append(WalkForwardFold(0, train_end, train_end, train_end + test_bars))
        train_end += step_bars
    return tuple(folds)


def run_walk_forward(
    bars: Sequence[OHLCBar],
    *,
    strategy_factory: Callable[[], WalkForwardStrategy],
    costs: BacktestCostProfile,
    train_bars: int,
    test_bars: int,
    step_bars: int,
) -> WalkForwardReport:
    folds = generate_walk_forward_folds(
        total_bars=len(bars), train_bars=train_bars,
        test_bars=test_bars, step_bars=step_bars,
    )
    reports: list[WalkForwardFoldReport] = []
    for fold in folds:
        training_slice = bars[fold.train_start_index:fold.train_end_index]
        test_slice = bars[fold.test_start_index:fold.test_end_index]
        if len(training_slice) < 2 or len(test_slice) < 2:
            continue
        strategy = strategy_factory()
        strategy.fit(training_slice)
        test_signals = strategy.generate_signals(test_slice)
        reports.append(WalkForwardFoldReport(
            fold, run_bar_backtest(test_slice, test_signals, costs=costs)
        ))
    return WalkForwardReport(tuple(reports))


def assess_walk_forward_promotion(
    report: WalkForwardReport,
    *,
    policy: PromotionPolicy,
) -> PromotionAssessment:
    folds = tuple(item.backtest.summary for item in report.folds)
    trade_count = sum(item.closed_trades for item in folds)
    profitable_folds = sum(item.net_pnl > 0 for item in folds)
    fold_count = len(folds)
    profitable_fraction = (
        Decimal(profitable_folds) / Decimal(fold_count) if fold_count else Decimal("0")
    )
    net_total = sum((item.net_pnl for item in folds), Decimal("0"))
    expectancy = net_total / Decimal(trade_count) if trade_count else None
    gross_profit = sum(
        (trade.net_pnl for item in report.folds for trade in item.backtest.trades
         if trade.is_closed and trade.net_pnl > 0), Decimal("0")
    )
    gross_loss = abs(sum(
        (trade.net_pnl for item in report.folds for trade in item.backtest.trades
         if trade.is_closed and trade.net_pnl < 0), Decimal("0")
    ))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else None
    max_drawdown = max((item.max_drawdown for item in folds), default=Decimal("0"))
    reasons: list[str] = []
    if fold_count < policy.minimum_folds:
        reasons.append("INSUFFICIENT_WALK_FORWARD_FOLDS")
    if trade_count < policy.minimum_oos_trades:
        reasons.append("INSUFFICIENT_OUT_OF_SAMPLE_TRADES")
    if profitable_fraction < policy.minimum_profitable_fold_fraction:
        reasons.append("PROFITABLE_FOLD_FRACTION_BELOW_POLICY")
    if expectancy is None or expectancy < policy.minimum_expectancy:
        reasons.append("NET_EXPECTANCY_BELOW_POLICY")
    if profit_factor is None or profit_factor < policy.minimum_profit_factor:
        reasons.append("PROFIT_FACTOR_BELOW_POLICY")
    if max_drawdown > policy.maximum_drawdown:
        reasons.append("MAX_DRAWDOWN_ABOVE_POLICY")
    eligible = not reasons
    return PromotionAssessment(
        eligible, tuple(reasons), fold_count, trade_count, profitable_fraction,
        expectancy, profit_factor, max_drawdown,
        "ELIGIBLE_FOR_DEMO_REVIEW" if eligible else "REJECTED",
    )
