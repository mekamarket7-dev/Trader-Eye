"""Provision one account-bound PostgreSQL LOGIN for a Trader Eye Windows Agent.

The script is intentionally operator-run. It never provisions credentials in CI and
never prints passwords, HMAC keys, or connection URLs.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import stat
import sys
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit


_AGENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")


def validate_identity(
    agent_id: str,
    broker_name: str,
    server_name: str,
    login_id: int,
    account_currency: str,
) -> None:
    if not _AGENT_ID.fullmatch(agent_id):
        raise ValueError("agent_id must be 1..100 safe ASCII identity characters")
    if not broker_name.strip() or len(broker_name) > 200:
        raise ValueError("broker_name must contain 1..200 non-whitespace characters")
    if not server_name.strip() or len(server_name) > 200:
        raise ValueError("server_name must contain 1..200 non-whitespace characters")
    if type(login_id) is not int or login_id <= 0:
        raise ValueError("login_id must be a positive integer")
    if not account_currency.strip() or len(account_currency) > 16:
        raise ValueError("account_currency must contain 1..16 non-whitespace characters")


def database_role_name(agent_id: str) -> str:
    """Return a deterministic, collision-resistant PostgreSQL identifier."""
    if not _AGENT_ID.fullmatch(agent_id):
        raise ValueError("invalid agent_id")
    digest = hashlib.sha256(agent_id.encode("utf-8")).hexdigest()[:16]
    return f"te_agent_{digest}"


def build_agent_database_url(admin_url: str, role_name: str, password: str) -> str:
    """Reuse the operator-supplied direct PostgreSQL endpoint with a dedicated role."""
    parsed = urlsplit(admin_url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
        raise ValueError("provisioning URL must be a PostgreSQL URL")
    if not parsed.path or parsed.path == "/":
        raise ValueError("provisioning URL must include a database name")
    if parsed.hostname.startswith("aws-") and ".pooler.supabase.com" in parsed.hostname:
        raise ValueError("use the Supabase direct database endpoint, not the transaction pooler")
    query = parse_qs(parsed.query, keep_blank_values=True)
    sslmode = query.get("sslmode", ["require"])[-1].lower()
    if sslmode not in {"require", "verify-ca", "verify-full"}:
        raise ValueError("database TLS must use sslmode=require, verify-ca, or verify-full")
    query["sslmode"] = [sslmode]
    netloc = f"{quote(role_name, safe='')}:{quote(password, safe='')}@{parsed.hostname}"
    if parsed.port:
        netloc += f":{parsed.port}"
    return urlunsplit((parsed.scheme, netloc, parsed.path, urlencode(query, doseq=True), ""))


def _write_private_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    descriptor = os.open(path, flags, stat.S_IRUSR | stat.S_IWUSR)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        try:
            path.unlink(missing_ok=True)
        finally:
            raise
    if os.name != "nt":
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)


def provision(args: argparse.Namespace) -> Path:
    try:
        import psycopg
        from psycopg import sql
    except ImportError as exc:
        raise RuntimeError("Install the PostgreSQL extra: pip install -e '.[postgres]'") from exc

    admin_url = os.environ.get("TRADER_EYE_PROVISIONING_DATABASE_URL", "").strip()
    if not admin_url:
        raise RuntimeError("TRADER_EYE_PROVISIONING_DATABASE_URL is required in the operator environment")

    validate_identity(
        args.agent_id, args.broker_name, args.server_name, args.login_id, args.account_currency
    )
    role_name = database_role_name(args.agent_id)
    password = secrets.token_urlsafe(48)
    hmac_secret = secrets.token_bytes(48)
    hmac_b64 = base64.b64encode(hmac_secret).decode("ascii")
    agent_url = build_agent_database_url(admin_url, role_name, password)
    role_comment = f"trader-eye-agent:{args.agent_id}"
    output = Path(args.output).expanduser().resolve()
    if output.exists():
        raise FileExistsError(f"refusing to overwrite existing secret bundle: {output}")
    payload: dict[str, object] = {
        "agent_id": args.agent_id,
        "database_role": role_name,
        "cloud_core": {
            "TRADER_EYE_AGENT_DATABASE_URLS_JSON": json.dumps(
                {args.agent_id: agent_url}, separators=(",", ":")
            ),
            "TRADER_EYE_AGENT_KEYS_JSON": json.dumps(
                {
                    args.agent_id: {
                        "secret_b64": hmac_b64,
                        "account_login": args.login_id,
                        "broker_server": args.server_name,
                        "account_currency": args.account_currency,
                    }
                },
                separators=(",", ":"),
            ),
        },
        "windows_agent": {
            "TRADER_EYE_AGENT_ID": args.agent_id,
            "TRADER_EYE_AGENT_HMAC_KEY_B64": hmac_b64,
            "TRADER_EYE_CLOUD_URL": "SET_AFTER_CLOUD_CORE_DEPLOYMENT",
        },
    }
    _write_private_json(output, payload)
    try:
        with psycopg.connect(admin_url, connect_timeout=10) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT agent_id, database_role_name, broker_name, server_name,
                              login_id, account_currency
                       FROM trader_eye.agent_principals
                       WHERE agent_id = %s
                          OR (broker_name = %s AND server_name = %s AND login_id = %s)""",
                    (args.agent_id, args.broker_name, args.server_name, args.login_id),
                )
                existing = cursor.fetchall()
                expected = (
                    args.agent_id, role_name, args.broker_name, args.server_name,
                    args.login_id, args.account_currency,
                )
                if existing and (
                    len(existing) != 1
                    or tuple(
                        str(value) if index in {0, 1, 2, 3, 5} else value
                        for index, value in enumerate(existing[0])
                    ) != expected
                ):
                    raise RuntimeError(
                        "Agent/account identity conflicts with an existing principal mapping; "
                        "no role or mapping was changed"
                    )
    
                cursor.execute(
                    """SELECT oid, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole,
                              rolreplication, rolbypassrls,
                              shobj_description(oid, 'pg_authid')
                       FROM pg_roles WHERE rolname = %s""",
                    (role_name,),
                )
                role = cursor.fetchone()
                if role is not None and role[7] != role_comment:
                    raise RuntimeError("deterministic role name exists but is not owned by this Agent")
                if role is None:
                    cursor.execute(
                        sql.SQL(
                            "CREATE ROLE {} LOGIN PASSWORD {} INHERIT NOSUPERUSER "
                            "NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
                        ).format(sql.Identifier(role_name), sql.Literal(password))
                    )
                else:
                    cursor.execute(
                        sql.SQL(
                            "ALTER ROLE {} WITH LOGIN PASSWORD {} INHERIT NOSUPERUSER "
                            "NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
                        ).format(sql.Identifier(role_name), sql.Literal(password))
                    )
                cursor.execute(
                    sql.SQL("COMMENT ON ROLE {} IS {}").format(
                        sql.Identifier(role_name), sql.Literal(role_comment)
                    )
                )
                cursor.execute(
                    sql.SQL("GRANT trader_eye_backend TO {}").format(sql.Identifier(role_name))
                )
                cursor.execute(
                    """INSERT INTO trader_eye.agent_principals
                       (agent_id, database_role_name, broker_name, server_name, login_id, account_currency)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (agent_id) DO NOTHING""",
                    (
                        args.agent_id, role_name, args.broker_name, args.server_name,
                        args.login_id, args.account_currency,
                    ),
                )
                cursor.execute(
                    """SELECT agent_id, database_role_name, broker_name, server_name,
                              login_id, account_currency
                       FROM trader_eye.agent_principals WHERE agent_id = %s""",
                    (args.agent_id,),
                )
                persisted = cursor.fetchone()
                if persisted is None:
                    raise RuntimeError("principal mapping was not persisted")
                normalized = tuple(
                    str(value) if index in {0, 1, 2, 3, 5} else value
                    for index, value in enumerate(persisted)
                )
                if normalized != expected:
                    raise RuntimeError(
                        "persisted principal mapping does not match requested identity"
                    )
                cursor.execute(
                    """SELECT r.rolcanlogin, r.rolsuper, r.rolcreatedb, r.rolcreaterole,
                              r.rolreplication, r.rolbypassrls,
                              pg_has_role(r.rolname, 'trader_eye_backend', 'MEMBER')
                       FROM pg_roles r WHERE r.rolname = %s""",
                    (role_name,),
                )
                attrs = cursor.fetchone()
                if attrs is None or attrs != (True, False, False, False, False, False, True):
                    raise RuntimeError("dedicated database role failed least-privilege verification")
    
    except Exception:
        output.unlink(missing_ok=True)
        raise
    return output


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Provision a least-privilege, account-bound Trader Eye Agent identity."
    )
    parser.add_argument("--agent-id", default="windows-primary")
    parser.add_argument("--broker-name", required=True)
    parser.add_argument("--server-name", required=True)
    parser.add_argument("--login-id", required=True, type=int)
    parser.add_argument("--account-currency", required=True)
    parser.add_argument(
        "--output", default=".secrets/trader-eye-windows-primary.json",
        help="new local file (must not already exist); contains secrets, never commit it",
    )
    args = parser.parse_args()
    try:
        output = provision(args)
    except Exception as exc:
        print(f"Provisioning failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"Provisioned Agent principal. Secret bundle written with owner-only permissions: {output}")
    print("Upload the two cloud_core values as Railway sealed variables and configure the Windows Agent values locally.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
