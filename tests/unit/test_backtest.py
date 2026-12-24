from datetime import datetime, timedelta, timezone
from decimal import Decimal

from trader_eye_domain.backtest import (
    BacktestCostProfile,
    BacktestSignal,
    PromotionPolicy,
    WalkForwardReport,
    assess_walk_forward_promotion,
    generate_walk_forward_folds,
    run_bar_backtest,
)
from trader_eye_domain.market_data import BarTimeframe, OHLCBar


START = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)


def bar(index, opened, high, low, closed):
    return OHLCBar(
        "EURUSD", BarTimeframe.M5, START + timedelta(minutes=5 * index),
        Decimal(opened), Decimal(high), Decimal(low), Decimal(closed),
        100, 10, 0, START + timedelta(minutes=5 * (index + 1)),
    )


def costs():
    return BacktestCostProfile(
        "USD", Decimal("0.00001"), Decimal("0.00001"), Decimal("1"),
        10, Decimal("7"), Decimal("2"), Decimal("0"),
    )


def signal(signal_time, *, stop="1.090", target="1.120"):
    return BacktestSignal(
        "signal-1", "structure-breakout", "v1", "EURUSD", "M5",
        signal_time, "BUY", Decimal(stop), Decimal(target), Decimal("0.1"),
    )


def test_backtest_enters_next_bar_and_uses_stop_first_when_both_levels_touch():
    bars = (
        bar(0, "1.100", "1.105", "1.099", "1.103"),
        bar(1, "1.104", "1.130", "1.080", "1.110"),
        bar(2, "1.110", "1.115", "1.105", "1.112"),
    )
    report = run_bar_backtest(
        bars, (signal(bars[0].close_time_utc),), costs=costs()
    )
    trade = report.trades[0]
    assert trade.entry_price == Decimal("1.104")
    assert trade.exit_price == Decimal("1.090")
    assert trade.exit_reason == "STOP_FIRST_SAME_BAR"
    assert trade.same_bar_stop_target_ambiguity is True
    assert report.summary.closed_trades == 1
    assert report.summary.total_cost > 0


def test_backtest_models_gap_through_stop_at_adverse_open():
    bars = (
        bar(0, "1.100", "1.105", "1.099", "1.103"),
        bar(1, "1.080", "1.110", "1.075", "1.090"),
    )
    report = run_bar_backtest(
        bars, (signal(bars[0].close_time_utc),), costs=costs()
    )
    assert report.trades[0].exit_reason == "STOP_GAP"
    assert report.trades[0].exit_price == Decimal("1.080")


def test_backtest_marks_end_of_data_position_open_and_excludes_it_from_closed_stats():
    bars = (
        bar(0, "1.100", "1.105", "1.099", "1.103"),
        bar(1, "1.104", "1.110", "1.100", "1.108"),
        bar(2, "1.108", "1.115", "1.105", "1.112"),
    )
    report = run_bar_backtest(
        bars, (signal(bars[0].close_time_utc),), costs=costs()
    )
    assert report.trades[0].is_closed is False
    assert report.trades[0].exit_reason == "OPEN_AT_END"
    assert report.summary.open_at_end == 1
    assert report.summary.closed_trades == 0


def test_walk_forward_folds_are_chronological_and_promotion_fails_without_oos_evidence():
    folds = generate_walk_forward_folds(
        total_bars=100, train_bars=40, test_bars=20, step_bars=10,
    )
    assert len(folds) == 5
    assert all(fold.train_end_index == fold.test_start_index for fold in folds)
    assessment = assess_walk_forward_promotion(
        WalkForwardReport(()),
        policy=PromotionPolicy(
            minimum_folds=3, minimum_oos_trades=30,
            minimum_profitable_fold_fraction=Decimal("0.6"),
            minimum_profit_factor=Decimal("1.2"),
            minimum_expectancy=Decimal("0.1"),
            maximum_drawdown=Decimal("100"),
        ),
    )
    assert assessment.eligible_for_demo_review is False
    assert assessment.decision == "REJECTED"
    assert "INSUFFICIENT_OUT_OF_SAMPLE_TRADES" in assessment.reason_codes
