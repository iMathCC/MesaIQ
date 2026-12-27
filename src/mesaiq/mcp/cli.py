"""Command ``mesaiq-mcp`` and composition root of the MCP server. Only stdio."""

import argparse
import asyncio
import contextlib
import logging
import os
import signal
import sys
from importlib.metadata import version
from pathlib import Path
from uuid import UUID

from mcp.server.stdio import stdio_server
from pydantic import ValidationError

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.use_cases.run_read_tool import RunReadToolUseCase
from mesaiq.config import McpSettings
from mesaiq.infrastructure.ai.local_embedding_adapter import LocalEmbeddingAdapter
from mesaiq.infrastructure.database.read_only import (
    UnsafeDatabaseUserError,
    create_read_only_engine,
    ensure_read_only_user,
)
from mesaiq.infrastructure.database.session import create_session_factory
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from mesaiq.mcp.server import build_server

logger = logging.getLogger(__name__)

EXIT_REFUSED = 2


class StartRefusedError(Exception):
    """The server must not start. The message is shown to the user."""


class SafeFormatter(logging.Formatter):
    """Hide what the libraries say: their messages may quote SQL, arguments or addresses."""

    def format(self, record: logging.LogRecord) -> str:
        if record.name.partition(".")[0] != "mesaiq":
            kind = record.exc_info[0] if record.exc_info else None
            record = logging.LogRecord(
                record.name,
                record.levelno,
                record.pathname,
                record.lineno,
                "message hidden (%s)",
                (kind.__name__ if kind else "no exception",),
                None,
            )
        return super().format(record)


def configure_logging(level: str) -> None:
    """Everything goes to stderr: stdout belongs to the protocol."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(name)s — %(message)s"))
    logging.basicConfig(level=logging.WARNING, handlers=[handler], force=True)
    logging.getLogger("mesaiq").setLevel(level)


def load_settings(env_file: Path | None) -> McpSettings:
    """Read the environment and the file chosen by the user, and nothing else."""
    if env_file is not None and not env_file.is_file():
        raise StartRefusedError("o arquivo de --env-file não existe")
    try:
        # pydantic-settings fills required fields from the environment.
        return McpSettings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as exc:
        error = exc.errors(include_input=False, include_url=False, include_context=False)[0]
        variable = f"MESAIQ_{str(error['loc'][0]).upper()}" if error["loc"] else "MESAIQ_*"
        if error["type"] == "missing":
            raise StartRefusedError(
                f"falta a variável {variable}, com a conexão do usuário só de leitura"
            ) from None
        raise StartRefusedError(f"a variável {variable} é inválida") from None


async def serve(settings: McpSettings, restaurant_id: UUID) -> None:
    """Check the barriers and the restaurant, then serve until the client closes stdin."""
    try:
        engine = create_read_only_engine(settings.mcp_database_url.get_secret_value())
    except Exception:  # its message may quote the address
        raise StartRefusedError("a variável MESAIQ_MCP_DATABASE_URL é inválida") from None
    embeddings = LocalEmbeddingAdapter()
    sessions = create_session_factory(engine)
    try:
        try:
            await ensure_read_only_user(engine)
            async with SqlAlchemyUnitOfWork(sessions) as uow:
                restaurant = await uow.restaurants.get_by_id(restaurant_id)
        except UnsafeDatabaseUserError as exc:
            raise StartRefusedError(str(exc)) from None
        except Exception as exc:
            raise StartRefusedError(
                f"não foi possível consultar o banco ({type(exc).__name__})"
            ) from None
        if restaurant is None:
            raise StartRefusedError("o restaurante de --restaurant-id não existe neste banco")

        use_case = RunReadToolUseCase(
            uow_factory=lambda: SqlAlchemyUnitOfWork(sessions),
            embeddings=embeddings,
            config=AnalysisConfig(
                provider_name=settings.analysis_provider_name,
                model_name=settings.analysis_model_name,
                prompt_version=settings.analysis_prompt_version,
            ),
            restaurant_id=restaurant_id,
        )
        server = build_server(use_case, version("mesaiq"))
        # The SDK keeps stdout for itself. A stray print of a library goes to stderr.
        async with stdio_server() as (read, write):
            with contextlib.redirect_stdout(sys.stderr):
                logger.info("MCP server ready")
                await server.run(read, write, server.create_initialization_options())
        logger.info("MCP server closed by the client")
    finally:
        embeddings.close()
        await engine.dispose()


def main() -> None:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(
        prog="mesaiq-mcp",
        description="Servidor MCP só de leitura do MesaIQ, por stdio. "
        "A conexão vem de MESAIQ_MCP_DATABASE_URL.",
    )
    parser.add_argument("--restaurant-id", type=UUID, required=True, help="UUID do restaurante")
    parser.add_argument(
        "--env-file", type=Path, help="arquivo com as variáveis; as do ambiente têm preferência"
    )
    args = parser.parse_args()
    # Ctrl+C ends the process at once. Python's own handling would wait for the thread that
    # reads stdin. Nothing is lost: the server only reads.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    code = 0
    try:
        settings = load_settings(args.env_file)
        configure_logging(settings.log_level)
        asyncio.run(serve(settings, args.restaurant_id))
    except StartRefusedError as exc:
        print(f"mesaiq-mcp não iniciou: {exc}.", file=sys.stderr)
        code = EXIT_REFUSED
    except BaseException as exc:
        # A traceback could show SQL, arguments or the address of the database.
        print(f"mesaiq-mcp parou por um erro interno ({type(exc).__name__}).", file=sys.stderr)
        code = 1
    # The client has gone and everything was closed. A normal exit would wait for a search
    # model still being downloaded or loaded in its thread.
    sys.stderr.flush()
    os._exit(code)
