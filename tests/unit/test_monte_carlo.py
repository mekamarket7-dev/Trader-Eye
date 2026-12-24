from decimal import Decimal

import pytest

from trader_eye_domain.monte_carlo import bootstrap_trade_outcomes


def test_trade_bootstrap_is_deterministic_and_reports_tail_risk():
    outcomes = (
        Decimal("10"), Decimal("12"), Decimal("-8"), Decimal("5"),
        Decimal("-6"), Decimal("9"), Decimal("-4"), Decimal("7"),
    )
    first = bootstrap_trade_outcomes(outcomes, simulations=500, seed=123)
    second = bootstrap_trade_outcomes(outcomes, simulations=500, seed=123)
    assert first == second
    assert first.method == "IID_TRADE_OUTCOME_BOOTSTRAP"
    assert Decimal("0") <= first.probability_of_loss <= Decimal("1")
    assert first.percentile_95_max_drawdown >= 0
    assert "DESTROYS_SERIAL_DEPENDENCE" in first.limitations[0]


def test_trade_bootstrap_rejects_insufficient_or_non_finite_data():
    with pytest.raises(ValueError, match="at least two"):
        bootstrap_trade_outcomes((Decimal("1"),))
    with pytest.raises(ValueError, match="finite"):
        bootstrap_trade_outcomes((Decimal("1"), Decimal("NaN")))
