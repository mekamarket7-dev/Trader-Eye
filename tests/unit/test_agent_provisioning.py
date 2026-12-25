from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "provision_agent_principal.py"
SPEC = importlib.util.spec_from_file_location("provision_agent_principal", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_agent_role_name_is_deterministic_and_does_not_embed_agent_input() -> None:
    role = MODULE.database_role_name("windows-primary")
    assert role == MODULE.database_role_name("windows-primary")
    assert role.startswith("te_agent_")
    assert len(role) <= 63
    assert "windows-primary" not in role


@pytest.mark.parametrize(
    ("agent_id", "broker", "server", "login", "currency"),
    [
        ("", "Broker", "Server", 123, "USD"),
        ("x" * 101, "Broker", "Server", 123, "USD"),
        ("windows primary", "Broker", "Server", 123, "USD"),
        ("windows-primary", "", "Server", 123, "USD"),
        ("windows-primary", "Broker", "", 123, "USD"),
        ("windows-primary", "Broker", "Server", 0, "USD"),
        ("windows-primary", "Broker", "Server", 123, ""),
    ],
)
def test_invalid_agent_identity_is_rejected(agent_id, broker, server, login, currency) -> None:
    with pytest.raises(ValueError):
        MODULE.validate_identity(agent_id, broker, server, login, currency)


def test_database_url_requires_tls_and_rejects_transaction_pooler() -> None:
    with pytest.raises(ValueError, match="TLS"):
        MODULE.build_agent_database_url(
            "postgresql://postgres:secret@db.example.supabase.co/postgres?sslmode=disable",
            "te_agent_123", "pw",
        )
    with pytest.raises(ValueError, match="pooler"):
        MODULE.build_agent_database_url(
            "postgresql://postgres:secret@aws-0-us-east-1.pooler.supabase.com/postgres",
            "te_agent_123", "pw",
        )


def test_database_url_uses_dedicated_role_and_encodes_password() -> None:
    result = MODULE.build_agent_database_url(
        "postgresql://postgres:admin@db.example.supabase.co:5432/postgres?sslmode=require",
        "te_agent_123", "p@ss:/word",
    )
    assert result == (
        "postgresql://te_agent_123:p%40ss%3A%2Fword@db.example.supabase.co:5432/"
        "postgres?sslmode=require"
    )
    assert "admin" not in result
