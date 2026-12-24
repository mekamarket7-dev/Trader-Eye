from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trader_eye_persistence.experiment_registry import (
    ExperimentConflict,
    ExperimentRecord,
    SQLiteExperimentRegistry,
)


NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def record(*, metrics=None):
    return ExperimentRecord(
        run_id="run-001",
        strategy_id="structure-breakout",
        strategy_version="v1.2.0",
        dataset_fingerprint="a" * 64,
        config_sha256="b" * 64,
        source_commit_sha="c" * 40,
        artifact_sha256="d" * 64,
        started_at_utc=NOW,
        completed_at_utc=NOW + timedelta(minutes=10),
        promotion_decision="REJECTED",
        metrics=metrics or {"net_expectancy": Decimal("1.25"), "trades": 42},
    )


def test_experiment_registry_is_append_only_and_idempotent(tmp_path):
    with SQLiteExperimentRegistry(tmp_path / "experiments.sqlite3") as registry:
        assert registry.record(record()) is True
        assert registry.record(record()) is False
        saved = registry.get("run-001")
        assert saved is not None
        assert saved.strategy_id == "structure-breakout"
        assert saved.metrics["net_expectancy"] == "1.25"
        assert saved.metrics["trades"] == 42


def test_experiment_registry_rejects_reuse_of_run_id_with_changed_metrics(tmp_path):
    with SQLiteExperimentRegistry(tmp_path / "experiments.sqlite3") as registry:
        registry.record(record())
        with pytest.raises(ExperimentConflict, match="different immutable evidence"):
            registry.record(record(metrics={"net_expectancy": "99", "trades": 42}))


def test_experiment_record_rejects_invalid_hash_and_time_order():
    with pytest.raises(ValueError, match="hash"):
        ExperimentRecord(
            "run", "strategy", "v1", "bad", "b" * 64, "c" * 40, "d" * 64,
            NOW, NOW, "REJECTED", {},
        )
    with pytest.raises(ValueError, match="precede"):
        ExperimentRecord(
            "run", "strategy", "v1", "a" * 64, "b" * 64, "c" * 40, "d" * 64,
            NOW + timedelta(minutes=1), NOW, "REJECTED", {},
        )


def test_experiment_registry_detects_modified_persisted_metrics(tmp_path):
    with SQLiteExperimentRegistry(tmp_path / "tampered.sqlite3") as registry:
        registry.record(record())
        registry._db.execute(
            "UPDATE strategy_experiments SET metrics_json=? WHERE run_id=?",
            ('{"net_expectancy":"999"}', "run-001"),
        )
        registry._db.commit()
        with pytest.raises(ExperimentConflict, match="hash does not match"):
            registry.get("run-001")
