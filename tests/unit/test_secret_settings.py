from pathlib import Path

import pytest

from trader_eye_persistence.secrets import read_secret_setting


def test_secret_setting_reads_inline_value():
    assert read_secret_setting(
        {"TRADER_EYE_DATABASE_URL": "postgresql://runtime:pw@db.example/postgres"},
        "TRADER_EYE_DATABASE_URL",
        "TRADER_EYE_DATABASE_URL_FILE",
    ) == "postgresql://runtime:pw@db.example/postgres"


def test_secret_setting_reads_mounted_file_and_trims_newlines(tmp_path: Path):
    secret_file = tmp_path / "database-url"
    secret_file.write_text("postgresql://runtime:pw@db.example/postgres\n", encoding="utf-8")
    assert read_secret_setting(
        {"TRADER_EYE_DATABASE_URL_FILE": str(secret_file)},
        "TRADER_EYE_DATABASE_URL",
        "TRADER_EYE_DATABASE_URL_FILE",
    ) == "postgresql://runtime:pw@db.example/postgres"


def test_secret_setting_rejects_inline_and_file_values_together(tmp_path: Path):
    secret_file = tmp_path / "secret"
    secret_file.write_text("mounted-secret", encoding="utf-8")
    with pytest.raises(ValueError, match="configure either"):
        read_secret_setting(
            {
                "TRADER_EYE_DATABASE_URL": "inline-secret",
                "TRADER_EYE_DATABASE_URL_FILE": str(secret_file),
            },
            "TRADER_EYE_DATABASE_URL",
            "TRADER_EYE_DATABASE_URL_FILE",
        )


def test_secret_setting_fails_closed_for_missing_or_empty_file(tmp_path: Path):
    with pytest.raises(RuntimeError, match="cannot be read"):
        read_secret_setting(
            {"TRADER_EYE_DATABASE_URL_FILE": str(tmp_path / "missing")},
            "TRADER_EYE_DATABASE_URL",
            "TRADER_EYE_DATABASE_URL_FILE",
        )
    empty_file = tmp_path / "empty"
    empty_file.write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError, match="is empty"):
        read_secret_setting(
            {"TRADER_EYE_DATABASE_URL_FILE": str(empty_file)},
            "TRADER_EYE_DATABASE_URL",
            "TRADER_EYE_DATABASE_URL_FILE",
        )
