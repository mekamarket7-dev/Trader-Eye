"""Durable UTC risk-day anchors and cash-flow-adjusted equity high-water marks."""
from __future__ import annotations

import hashlib
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path


class RiskDayStateUnavailable(RuntimeError):
    """A trustworthy daily anchor cannot be established from current evidence."""


class RiskDayStateIntegrityError(RuntimeError):
    """Persisted risk-day state conflicts with the account's immutable identity."""


class RiskDayStateOutOfOrder(RuntimeError):
    """An older or conflicting account observation was received."""


@dataclass(frozen=True, slots=True)
class RiskDayState:
    account_ref: str
    risk_date: date
    currency: str
    day_start_utc: datetime
    day_open_equity: Decimal
    cashflow_adjusted_high_watermark_equity: Decimal
    cumulative_cash_flow: Decimal
    last_observed_at_utc: datetime
    last_equity: Decimal
    high_watermark_valid: bool


def _utc(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be normalized to UTC")


def _decimal(value: Decimal, field: str, *, positive: bool = False) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{field} must be a finite Decimal")
    if positive and value <= 0:
        raise ValueError(f"{field} must be positive")


def _state(row: sqlite3.Row) -> RiskDayState:
    return RiskDayState(
        account_ref=str(row["account_ref"]),
        risk_date=date.fromisoformat(str(row["risk_date"])),
        currency=str(row["currency"]),
        day_start_utc=datetime.fromisoformat(str(row["day_start_utc"])),
        day_open_equity=Decimal(str(row["day_open_equity"])),
        cashflow_adjusted_high_watermark_equity=Decimal(str(row["high_watermark_equity"])),
        cumulative_cash_flow=Decimal(str(row["cumulative_cash_flow"])),
        last_observed_at_utc=datetime.fromisoformat(str(row["last_observed_at_utc"])),
        last_equity=Decimal(str(row["last_equity"])),
        high_watermark_valid=bool(row["high_watermark_valid"]),
    )


class SQLiteRiskDayStateStore:
    """SQLite WAL state store; unknown history or missed sampling fails closed.

    A first anchor and each UTC-day rollover must be observed close to midnight.
    The anchor timestamp itself becomes the risk-day start, so cash flows before
    that observation are already reflected in opening equity. High-water marks
    remain invalid after an observation gap until a separately reviewed reset.
    """

    def __init__(self, database_path: str | Path) -> None:
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(
            self.path, timeout=10.0, isolation_level=None, check_same_thread=False
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA busy_timeout=10000")
        self._lock = threading.RLock()
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS risk_day_states (
                account_ref TEXT NOT NULL,
                risk_date TEXT NOT NULL,
                currency TEXT NOT NULL,
                day_start_utc TEXT NOT NULL,
                day_open_equity TEXT NOT NULL,
                high_watermark_equity TEXT NOT NULL,
                cumulative_cash_flow TEXT NOT NULL,
                last_observed_at_utc TEXT NOT NULL,
                last_equity TEXT NOT NULL,
                high_watermark_valid INTEGER NOT NULL CHECK(high_watermark_valid IN (0,1)),
                PRIMARY KEY (account_ref, risk_date)
            )"""
        )
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_risk_day_latest ON risk_day_states(account_ref,risk_date DESC)"
        )

    @staticmethod
    def _account_ref(account_key: str) -> str:
        normalized = account_key.strip()
        if not normalized or len(normalized) > 256:
            raise ValueError("account_key must contain 1..256 non-whitespace characters")
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    @staticmethod
    def _near_utc_midnight(value: datetime, tolerance_seconds: int) -> bool:
        seconds = (value - value.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
        return seconds <= tolerance_seconds

    def observe(
        self,
        *,
        account_key: str,
        currency: str,
        equity: Decimal,
        cumulative_cash_flow: Decimal,
        history_complete: bool,
        observed_at_utc: datetime,
        boundary_tolerance_seconds: int = 30,
        max_observation_gap_seconds: int = 60,
    ) -> RiskDayState:
        _utc(observed_at_utc, "observed_at_utc")
        _decimal(equity, "equity", positive=True)
        _decimal(cumulative_cash_flow, "cumulative_cash_flow")
        if not currency.strip():
            raise ValueError("currency is required")
        if type(history_complete) is not bool or not history_complete:
            raise RiskDayStateUnavailable("complete lifetime cash-flow history is required")
        if not 0 <= boundary_tolerance_seconds <= 300:
            raise ValueError("boundary_tolerance_seconds must be between 0 and 300")
        if max_observation_gap_seconds <= 0:
            raise ValueError("max_observation_gap_seconds must be positive")
        account_ref = self._account_ref(account_key)
        risk_date = observed_at_utc.date()
        date_text = risk_date.isoformat()
        timestamp_text = observed_at_utc.isoformat()

        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                latest_row = self._db.execute(
                    """SELECT * FROM risk_day_states
                       WHERE account_ref=? ORDER BY risk_date DESC LIMIT 1""",
                    (account_ref,),
                ).fetchone()

                if latest_row is None:
                    if not self._near_utc_midnight(observed_at_utc, boundary_tolerance_seconds):
                        raise RiskDayStateUnavailable(
                            "initial risk-day anchor was missed; wait for the next UTC boundary"
                        )
                    result = RiskDayState(
                        account_ref, risk_date, currency.upper(), observed_at_utc,
                        equity, equity, cumulative_cash_flow, observed_at_utc, equity, True,
                    )
                    self._insert(result)
                    self._db.execute("COMMIT")
                    return result

                previous = _state(latest_row)
                if previous.currency != currency.upper():
                    raise RiskDayStateIntegrityError("account deposit currency changed")
                if observed_at_utc < previous.last_observed_at_utc:
                    raise RiskDayStateOutOfOrder("account observation timestamp moved backwards")

                if observed_at_utc == previous.last_observed_at_utc:
                    if (
                        equity == previous.last_equity
                        and cumulative_cash_flow == previous.cumulative_cash_flow
                        and risk_date == previous.risk_date
                    ):
                        self._db.execute("COMMIT")
                        return previous
                    raise RiskDayStateOutOfOrder(
                        "same observation timestamp was reused with different account values"
                    )

                if risk_date < previous.risk_date:
                    raise RiskDayStateOutOfOrder("risk date moved backwards")

                cash_flow_delta = cumulative_cash_flow - previous.cumulative_cash_flow
                adjusted_high = previous.cashflow_adjusted_high_watermark_equity + cash_flow_delta
                gap_seconds = (observed_at_utc - previous.last_observed_at_utc).total_seconds()
                continuous = previous.high_watermark_valid and gap_seconds <= max_observation_gap_seconds

                if risk_date > previous.risk_date:
                    if not self._near_utc_midnight(observed_at_utc, boundary_tolerance_seconds):
                        raise RiskDayStateUnavailable(
                            "UTC risk-day rollover was missed; new daily anchor is unavailable"
                        )
                    previous_day_end = datetime.combine(
                        previous.risk_date + timedelta(days=1), time.min, tzinfo=timezone.utc
                    )
                    close_gap = (previous_day_end - previous.last_observed_at_utc).total_seconds()
                    continuous = continuous and 0 <= close_gap <= boundary_tolerance_seconds
                    result = RiskDayState(
                        account_ref, risk_date, currency.upper(), observed_at_utc,
                        equity, max(adjusted_high, equity), cumulative_cash_flow,
                        observed_at_utc, equity, continuous and adjusted_high > 0,
                    )
                    self._insert(result)
                else:
                    result = RiskDayState(
                        account_ref, risk_date, currency.upper(), previous.day_start_utc,
                        previous.day_open_equity, max(adjusted_high, equity),
                        cumulative_cash_flow, observed_at_utc, equity,
                        continuous and adjusted_high > 0,
                    )
                    self._update(result)
                self._db.execute("COMMIT")
                return result
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def _insert(self, state: RiskDayState) -> None:
        self._db.execute(
            """INSERT INTO risk_day_states
               (account_ref,risk_date,currency,day_start_utc,day_open_equity,
                high_watermark_equity,cumulative_cash_flow,last_observed_at_utc,
                last_equity,high_watermark_valid)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                state.account_ref, state.risk_date.isoformat(), state.currency,
                state.day_start_utc.isoformat(), str(state.day_open_equity),
                str(state.cashflow_adjusted_high_watermark_equity),
                str(state.cumulative_cash_flow), state.last_observed_at_utc.isoformat(),
                str(state.last_equity), int(state.high_watermark_valid),
            ),
        )

    def _update(self, state: RiskDayState) -> None:
        self._db.execute(
            """UPDATE risk_day_states SET high_watermark_equity=?,
               cumulative_cash_flow=?,last_observed_at_utc=?,last_equity=?,
               high_watermark_valid=? WHERE account_ref=? AND risk_date=?""",
            (
                str(state.cashflow_adjusted_high_watermark_equity),
                str(state.cumulative_cash_flow), state.last_observed_at_utc.isoformat(),
                str(state.last_equity), int(state.high_watermark_valid),
                state.account_ref, state.risk_date.isoformat(),
            ),
        )

    def latest(self, account_key: str) -> RiskDayState | None:
        account_ref = self._account_ref(account_key)
        with self._lock:
            row = self._db.execute(
                """SELECT * FROM risk_day_states WHERE account_ref=?
                   ORDER BY risk_date DESC LIMIT 1""",
                (account_ref,),
            ).fetchone()
        return None if row is None else _state(row)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> SQLiteRiskDayStateStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
