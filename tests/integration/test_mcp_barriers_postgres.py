"""The two barriers against writing, each one without the other, on mesaiq_test."""

import contextlib
import logging
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from mesaiq.application.use_cases.run_read_tool import RunReadToolUseCase
from mesaiq.config import McpSettings, Settings
from mesaiq.infrastructure.database.read_only import (
    READABLE_TABLES,
    STATEMENT_TIMEOUT_MS,
    UnsafeDatabaseUserError,
    create_read_only_engine,
    ensure_read_only_user,
)
from mesaiq.infrastructure.database.read_only_role import (
    RoleSetupError,
    role_name,
    setup_read_only_role,
)
from mesaiq.mcp import cli
from tests.database_guard import validate_test_database_url
from tests.integration.test_answers_postgres import _environment
from tests.integration.test_mcp_postgres import call, connect
from tests.mcp_helpers import ROLE, restricted_user, run_as_admin

pytestmark = pytest.mark.integration

READ_ONLY_TRANSACTION = "25006"
INSUFFICIENT_PRIVILEGE = "42501"
WRITES = [
    "INSERT INTO restaurants (id, name) VALUES (gen_random_uuid(), 'x')",
    *(f"DELETE FROM {table}" for table in READABLE_TABLES),  # noqa: S608 - fixed names
    "UPDATE reviews SET rating = 1",
    "TRUNCATE reviews CASCADE",
    "CREATE TABLE public.mcp_test (id int)",
    "DROP TABLE review_aspects",
]


@pytest.fixture
def admin_url() -> str:
    return validate_test_database_url(os.environ.get("MESAIQ_TEST_DATABASE_URL"))


@pytest.fixture
async def restricted_url(admin_url: str, tmp_path: Path) -> AsyncIterator[str]:
    async with restricted_user(admin_url, tmp_path / "mcp.env") as url:
        yield url


async def error_code(engine: AsyncEngine, statement: str) -> str | None:
    """Try, and always undo: with a barrier removed, the test must not lose any data."""
    async with engine.connect() as connection:
        try:
            await connection.execute(text(statement))
        except DBAPIError as exc:
            return getattr(exc.orig, "sqlstate", None)
        finally:
            await connection.rollback()
    return None


async def snapshot(engine: AsyncEngine) -> dict[str, tuple[int, str]]:
    """Rows and a hash of the content of every table, including those that are not read."""
    async with engine.connect() as connection:
        names = (
            await connection.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        ).all()
        found = {}
        for name in names:
            query = f"SELECT count(*), md5(string_agg(t::text, '|' ORDER BY t::text)) FROM {name} t"  # noqa: S608
            row = (await connection.execute(text(query))).one()
            found[name] = (row[0], row[1])
    return found


# --- one barrier at a time -----------------------------------------------------------


@pytest.mark.parametrize("statement", WRITES)
async def test_transaction_refuses_a_user_that_can_write(admin_url: str, statement: str) -> None:
    engine = create_read_only_engine(admin_url)
    assert await error_code(engine, statement) == READ_ONLY_TRANSACTION
    await engine.dispose()


async def test_user_is_refused_in_a_normal_transaction(restricted_url: str) -> None:
    engine = create_async_engine(restricted_url)
    async with engine.connect() as connection:
        assert await connection.scalar(text("SHOW transaction_read_only")) == "off"
    for statement in WRITES:
        # Dropping a table asks for its owner, which has the same code.
        assert await error_code(engine, statement) == INSUFFICIENT_PRIVILEGE, statement
    await engine.dispose()


async def test_user_reads_only_the_necessary_tables(restricted_url: str) -> None:
    engine = create_async_engine(restricted_url)
    for table in READABLE_TABLES:
        assert await error_code(engine, f"SELECT 1 FROM {table}") is None  # noqa: S608
    for table in ("import_jobs", "alembic_version"):
        assert await error_code(engine, f"SELECT 1 FROM {table}") == INSUFFICIENT_PRIVILEGE  # noqa: S608
    await engine.dispose()


async def test_tools_leave_every_table_as_it_was(
    admin_url: str, restricted_url: str, settings: Settings
) -> None:
    admin = create_async_engine(admin_url)
    engine = create_read_only_engine(restricted_url)
    async with _environment(settings) as env:
        before = await snapshot(admin)
        async with connect(engine, env.mine) as client:
            await call(client, "get_review_metrics")
            await call(client, "get_top_issues")
            await call(client, "search_reviews", query="pizza fria")
            await call(client, "get_review_details", review_id=str(env.reviews[0]))
        assert await snapshot(admin) == before
    assert set(READABLE_TABLES) < set(before) and before["reviews"][0] >= 12
    await engine.dispose()
    await admin.dispose()


# --- the check at startup ------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "undo", "problem"),
    [
        (f"GRANT INSERT ON reviews TO {ROLE}", "", "permissão de escrita"),
        (f"GRANT UPDATE (rating) ON reviews TO {ROLE}", "", "permissão de escrita"),
        (f"GRANT TRUNCATE ON import_jobs TO {ROLE}", "", "permissão de escrita"),
        (f"GRANT pg_write_all_data TO {ROLE}", "", "outro papel"),
        (f"ALTER ROLE {ROLE} CREATEROLE", "", "criar usuários"),
        (f"ALTER ROLE {ROLE} SUPERUSER", "", "superusuário"),
        (f"GRANT CREATE ON SCHEMA public TO {ROLE}", "", "criar objetos"),
        (
            f"CREATE TABLE mcp_owned (id int); ALTER TABLE mcp_owned OWNER TO {ROLE}",
            "DROP TABLE mcp_owned",
            "é dono",
        ),
        (f"REVOKE SELECT ON review_aspects FROM {ROLE}", "", "não pode ler"),  # noqa: S608
    ],
)
async def test_check_refuses_a_user_with_other_permissions(
    admin_url: str, restricted_url: str, change: str, undo: str, problem: str
) -> None:
    engine = create_read_only_engine(restricted_url)
    await ensure_read_only_user(engine)
    try:
        await run_as_admin(admin_url, *change.split("; "))
        with pytest.raises(UnsafeDatabaseUserError, match=problem):
            await ensure_read_only_user(engine)
    finally:
        if undo:
            await run_as_admin(admin_url, undo)
        await engine.dispose()


async def test_the_command_serves_with_read_only_transactions(
    restricted_url: str, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tools that the command builds use the READ ONLY engine, with a time limit."""
    seen: dict[str, Any] = {}

    class Spy:
        def __init__(self, use_case: RunReadToolUseCase, _: str) -> None:
            self._uow_factory: Any = use_case._uow_factory

        def create_initialization_options(self) -> None: ...

        async def run(self, *_: Any) -> None:
            async with self._uow_factory() as uow:
                for name in ("transaction_read_only", "statement_timeout"):
                    seen[name] = await uow._session.scalar(text(f"SHOW {name}"))

    @contextlib.asynccontextmanager
    async def no_stdio() -> AsyncIterator[tuple[None, None]]:
        yield None, None

    monkeypatch.setattr(cli, "build_server", Spy)
    monkeypatch.setattr(cli, "stdio_server", no_stdio)
    async with _environment(settings) as env:
        mcp_settings = McpSettings(mcp_database_url=SecretStr(restricted_url))
        await cli.serve(mcp_settings, env.mine)
    assert seen == {
        "transaction_read_only": "on",
        "statement_timeout": f"{STATEMENT_TIMEOUT_MS // 1000}s",
    }


# --- the command that creates the user -----------------------------------------------


async def test_setup_can_run_again_and_restores_the_permissions(
    admin_url: str, tmp_path: Path
) -> None:
    env_file = tmp_path / "private" / "mcp.env"
    async with restricted_user(admin_url, env_file) as url:
        assert env_file.stat().st_mode & 0o777 == 0o600
        saved = env_file.read_text()
        await run_as_admin(
            admin_url,
            f"GRANT INSERT, DELETE ON ALL TABLES IN SCHEMA public TO {ROLE}",
            f"GRANT CREATE ON SCHEMA public TO {ROLE}",
            f"ALTER ROLE {ROLE} CREATEDB",
        )
        env_file.chmod(0o644)
        assert await setup_read_only_role(admin_url, "mesaiq_test", env_file) == ROLE
        assert env_file.read_text() == saved
        assert env_file.stat().st_mode & 0o777 == 0o600
        engine = create_read_only_engine(url)
        await ensure_read_only_user(engine)
        await engine.dispose()


async def test_setup_never_replaces_another_file(admin_url: str, tmp_path: Path) -> None:
    env_file = tmp_path / "mcp.env"
    env_file.write_text("OUTRA=coisa\n")
    with pytest.raises(RoleSetupError, match="já existe"):
        await setup_read_only_role(admin_url, "mesaiq_test", env_file)
    assert env_file.read_text() == "OUTRA=coisa\n"


async def test_password_is_generated_and_reaches_no_log(
    admin_url: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.DEBUG)
    try:
        async with restricted_user(admin_url, tmp_path / "mcp.env") as url:
            password = make_url(url).password
    finally:
        logging.getLogger("sqlalchemy.engine").setLevel(logging.NOTSET)
    assert isinstance(password, str) and len(password) >= 32
    assert password != make_url(admin_url).password
    # The statements are in the log, with what PostgreSQL stores instead of the password.
    assert "SCRAM-SHA-256$" in caplog.text and password not in caplog.text


@pytest.mark.parametrize("name", ["", 'x"; DROP ROLE y', "Mesaiq", "a" * 60])
def test_role_name_refuses_anything_that_would_need_quotes(name: str) -> None:
    with pytest.raises(RoleSetupError):
        role_name(name)
