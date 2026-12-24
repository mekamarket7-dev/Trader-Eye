from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_persistence.risk_day_state import (
    RiskDayStateIntegrityError,
    RiskDayStateOutOfOrder,
    RiskDayStateUnavailable,
    SQLiteRiskDayStateStore,
)


MIDNIGHT = datetime(2026, 12, 24, 0, 0, 5, tzinfo=timezone.utc)


def observe(store, **overrides):
    values = {
        "account_key": "Demo-Server|123456",
        "currency": "USD",
        "equity": Decimal("10000"),
        "cumulative_cash_flow": Decimal("0"),
        "history_complete": True,
        "observed_at_utc": MIDNIGHT,
    }
    values.update(overrides)
    return store.observe(**values)


def test_initial_anchor_requires_complete_lifetime_history_and_midnight_window(tmp_path):
    with SQLiteRiskDayStateStore(tmp_path / "risk.sqlite") as store:
        with pytest.raises(RiskDayStateUnavailable, match="complete lifetime"):
            observe(store, history_complete=False)
        with pytest.raises(RiskDayStateUnavailable, match="initial risk-day anchor"):
            observe(store, observed_at_utc=MIDNIGHT + timedelta(minutes=3))
        state = observe(store)
        assert state.day_open_equity == Decimal("10000")
        assert state.day_start_utc == MIDNIGHT
        assert state.high_watermark_valid is True


def test_high_watermark_tracks_equity_and_cashflows_without_false_growth(tmp_path):
    with SQLiteRiskDayStateStore(tmp_path / "risk.sqlite") as store:
        first = observe(store)
        deposit = observe(
            store, equity=Decimal("10500"), cumulative_cash_flow=Decimal("500"),
            observed_at_utc=MIDNIGHT + timedelta(seconds=10),
        )
        assert deposit.cashflow_adjusted_high_watermark_equity == Decimal("10500")
        withdrawal = observe(
            store, equity=Decimal("10000"), cumulative_cash_flow=Decimal("0"),
            observed_at_utc=MIDNIGHT + timedelta(seconds=20),
        )
        assert withdrawal.cashflow_adjusted_high_watermark_equity == Decimal("10000")
        assert withdrawal.day_open_equity == first.day_open_equity


def test_same_day_restart_uses_durable_anchor(tmp_path):
    path = tmp_path / "risk.sqlite"
    with SQLiteRiskDayStateStore(path) as store:
        observe(store)
        observe(store, equity=Decimal("10100"), observed_at_utc=MIDNIGHT + timedelta(seconds=10))
    with SQLiteRiskDayStateStore(path) as restarted:
        state = observe(
            restarted, equity=Decimal("10050"),
            observed_at_utc=MIDNIGHT + timedelta(seconds=20),
        )
        assert state.day_open_equity == Decimal("10000")
        assert state.cashflow_adjusted_high_watermark_equity == Decimal("10100")


def test_daily_rollover_creates_new_anchor_only_at_boundary(tmp_path):
    with SQLiteRiskDayStateStore(tmp_path / "risk.sqlite") as store:
        observe(store, observed_at_utc=MIDNIGHT + timedelta(seconds=20))
        next_day = datetime(2026, 12, 25, 0, 0, 5, tzinfo=timezone.utc)
        state = observe(
            store, equity=Decimal("10200"), observed_at_utc=next_day,
        )
        assert state.day_open_equity == Decimal("10200")
        assert state.day_start_utc == next_day


def test_missed_sampling_gap_invalidates_high_watermark_until_review(tmp_path):
    with SQLiteRiskDayStateStore(tmp_path / "risk.sqlite") as store:
        observe(store)
        state = observe(
            store, equity=Decimal("10300"),
            observed_at_utc=MIDNIGHT + timedelta(minutes=2),
        )
        assert state.high_watermark_valid is False
        recovered = observe(
            store, equity=Decimal("10200"),
            observed_at_utc=MIDNIGHT + timedelta(minutes=2, seconds=5),
        )
        assert recovered.high_watermark_valid is False


def test_missed_utc_rollover_is_not_silently_anchored(tmp_path):
    with SQLiteRiskDayStateStore(tmp_path / "risk.sqlite") as store:
        observe(store, observed_at_utc=MIDNIGHT + timedelta(seconds=10))
        late = datetime(2026, 12, 25, 1, 0, tzinfo=timezone.utc)
        with pytest.raises(RiskDayStateUnavailable, match="rollover was missed"):
            observe(store, observed_at_utc=late)


def test_currency_change_and_backwards_time_fail_closed(tmp_path):
    with SQLiteRiskDayStateStore(tmp_path / "risk.sqlite") as store:
        observe(store)
        with pytest.raises(RiskDayStateIntegrityError, match="currency changed"):
            observe(store, currency="EUR", observed_at_utc=MIDNIGHT + timedelta(seconds=1))
        with pytest.raises(RiskDayStateOutOfOrder, match="moved backwards"):
            observe(store, observed_at_utc=MIDNIGHT - timedelta(seconds=1))


def test_same_timestamp_with_changed_equity_is_a_conflict(tmp_path):
    with SQLiteRiskDayStateStore(tmp_path / "risk.sqlite") as store:
        observe(store)
        with pytest.raises(RiskDayStateOutOfOrder, match="reused"):
            observe(store, equity=Decimal("9999"))


def test_accounts_are_isolated_and_account_key_is_not_persisted(tmp_path):
    path = tmp_path / "risk.sqlite"
    with SQLiteRiskDayStateStore(path) as store:
        observe(store)
        other = observe(
            store, account_key="Demo-Server|654321",
            observed_at_utc=MIDNIGHT + timedelta(seconds=1),
        )
        assert other.account_ref != store.latest("Demo-Server|123456").account_ref
        rows = store._db.execute("SELECT account_ref FROM risk_day_states").fetchall()
        assert len(rows) == 2
        assert all("123456" not in str(row["account_ref"]) for row in rows)
