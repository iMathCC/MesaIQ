"""Create, or bring back to its limits, the PostgreSQL user of the MCP server."""

import base64
import hashlib
import hmac
import os
import re
import secrets
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from mesaiq.infrastructure.database.read_only import (
    READABLE_TABLES,
    create_read_only_engine,
    ensure_read_only_user,
)

URL_VARIABLE = "MESAIQ_MCP_DATABASE_URL"
_SCRAM_ITERATIONS = 4096
_DATABASE_NAME = re.compile(r"[a-z_][a-z0-9_]{0,50}")


class RoleSetupError(Exception):
    """The user was not configured. The message never carries the password."""


def role_name(database: str) -> str:
    """One user per database, so that configuring one never breaks another."""
    if not _DATABASE_NAME.fullmatch(database):
        raise RoleSetupError("nome de banco inválido: use letras minúsculas, números e _")
    return f"{database}_mcp"


def scram_verifier(password: str) -> str:
    """What PostgreSQL stores. Sending it keeps the password out of the server's logs."""
    salt = secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _SCRAM_ITERATIONS)
    stored = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    server = hmac.digest(salted, b"Server Key", "sha256")
    encoded = [base64.b64encode(part).decode() for part in (salt, stored, server)]
    return f"SCRAM-SHA-256${_SCRAM_ITERATIONS}:{encoded[0]}${encoded[1]}:{encoded[2]}"


def _saved_password(env_file: Path, expected: URL) -> str | None:
    """Reuse the password of an earlier run. A file about something else is never replaced."""
    if not env_file.exists():
        return None
    try:
        saved = make_url(dotenv_values(env_file).get(URL_VARIABLE) or "")
    except Exception:
        saved = None
    if saved is None or not saved.password or saved != expected.set(password=saved.password):
        raise RoleSetupError(
            "o arquivo de conexão já existe e é de outra configuração; "
            "escolha outro caminho ou apague o arquivo"
        )
    env_file.chmod(0o600)
    return str(saved.password)


def _write_private(path: Path, content: str) -> None:
    """Create the file already closed to other users, and never over another one."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(content)


async def _configure(connection: AsyncConnection, role: str, verifier: str) -> None:
    """The names were validated, and the verifier has only base64 and ``$:-``."""
    exists = await connection.scalar(
        text("SELECT EXISTS (SELECT FROM pg_roles WHERE rolname = :role)"), {"role": role}
    )
    tables = ", ".join(f"public.{table}" for table in READABLE_TABLES)
    statements = [
        *([] if exists else [f'CREATE ROLE "{role}"']),
        f'ALTER ROLE "{role}" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION '
        f"NOBYPASSRLS PASSWORD '{verifier}'",
        f'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM "{role}"',
        f'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM "{role}"',
        f'REVOKE ALL ON SCHEMA public FROM "{role}"',
        f'GRANT USAGE ON SCHEMA public TO "{role}"',
        f'GRANT SELECT ON {tables} TO "{role}"',
    ]
    for statement in statements:
        await connection.exec_driver_sql(statement)


async def setup_read_only_role(admin_url: str, database: str, env_file: Path) -> str:
    """Create the user, save its connection and confirm that it can only read.

    Can run again: the password is kept and the permissions go back to the expected ones.
    Returns the name of the user.
    """
    role = role_name(database)
    admin = make_url(admin_url).set(database=database)
    # URL.set ignores None, which would keep the password of the administrator.
    url = admin.set(username=role)._replace(password=None)
    password = _saved_password(env_file, url)
    is_new = password is None
    password = password or secrets.token_urlsafe(32)

    engine = create_async_engine(admin, hide_parameters=True)
    try:
        async with engine.begin() as connection:
            await _configure(connection, role, scram_verifier(password))
    finally:
        await engine.dispose()

    complete = url.set(password=password).render_as_string(hide_password=False)
    if is_new:
        _write_private(env_file, f"{URL_VARIABLE}={complete}\n")
    restricted = create_read_only_engine(complete)
    try:
        await ensure_read_only_user(restricted)
    finally:
        await restricted.dispose()
    return role
