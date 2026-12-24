"""Local and cloud persistence adapters."""

from trader_eye_persistence.bar_store import BarHistoryConflict, SQLiteOHLCBarStore
from trader_eye_persistence.history_store import (
    BrokerHistoryConflict,
    HistorySyncResult,
    SQLiteBrokerHistoryStore,
)
from trader_eye_persistence.postgres_repository import (
    AccountIdentityConflict,
    BrokerSyncResult,
    OutOfOrderSnapshot,
    PersistenceIntegrityError,
    PostgresBrokerSnapshotRepository,
    ReplayDetected,
)
from trader_eye_persistence.secrets import read_secret_setting
from trader_eye_persistence.risk_day_state import (
    RiskDayState,
    RiskDayStateIntegrityError,
    RiskDayStateOutOfOrder,
    RiskDayStateUnavailable,
    SQLiteRiskDayStateStore,
)
from trader_eye_persistence.sqlite_journal import (
    JournalIntegrityError,
    JournalRecord,
    SQLiteEventJournal,
)

__all__ = [
    "BarHistoryConflict",
    "SQLiteOHLCBarStore",
    "BrokerHistoryConflict",
    "HistorySyncResult",
    "SQLiteBrokerHistoryStore",
    "read_secret_setting",
    "RiskDayState",
    "RiskDayStateIntegrityError",
    "RiskDayStateOutOfOrder",
    "RiskDayStateUnavailable",
    "SQLiteRiskDayStateStore",
    "AccountIdentityConflict",
    "BrokerSyncResult",
    "OutOfOrderSnapshot",
    "PersistenceIntegrityError",
    "PostgresBrokerSnapshotRepository",
    "ReplayDetected",
    "JournalIntegrityError",
    "JournalRecord",
    "SQLiteEventJournal",
]
