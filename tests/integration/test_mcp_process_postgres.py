"""The real process of the MCP server, over stdio, on mesaiq_test."""

import asyncio
import contextlib
import json
import os
import signal
import subprocess
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from mcp import Client, StdioServerParameters
from mcp.types import jsonrpc_message_adapter
from sqlalchemy.engine import make_url

from mesaiq.application.dtos.answers import TOOLS
from mesaiq.config import Settings
from mesaiq.infrastructure.database.read_only_role import URL_VARIABLE
from mesaiq.mcp import server as mcp_server
from tests.database_guard import validate_test_database_url
from tests.integration.test_answers_postgres import ROWS, _environment
from tests.mcp_helpers import START, Finished, process_environment, raw_server, restricted_user

pytestmark = pytest.mark.integration

# A search model that writes to stdout in every possible way while it is loaded.
NOISY_MODEL = """
import os, subprocess
from mesaiq.infrastructure.ai import local_embedding_adapter as adapter

class Model:
    def embed(self, documents):
        print("ruido do modelo")
        return [[1.0] + [0.0] * 383 for _ in documents]

def load():
    print("ruido do carregamento")
    os.write(1, b"ruido direto\\n")
    subprocess.run(["echo", "ruido de outro processo"])
    return Model()

adapter.LocalEmbeddingAdapter.__init__.__defaults__ = (load,)
"""
STUCK_MODEL = """
import time
from mesaiq.application.use_cases import run_read_tool
from mesaiq.infrastructure.ai import local_embedding_adapter as adapter

run_read_tool.RunReadToolUseCase.__init__.__defaults__ = (0.5,)
adapter.LocalEmbeddingAdapter.__init__.__defaults__ = (lambda: time.sleep(60),)
"""


@dataclass
class Setup:
    admin_url: str
    url: str
    env_file: Path
    restaurant: UUID

    @property
    def arguments(self) -> tuple[str, str]:
        return ("--restaurant-id", str(self.restaurant))


@pytest.fixture
async def setup(settings: Settings, tmp_path: Path) -> AsyncIterator[Setup]:
    admin_url = validate_test_database_url(os.environ.get("MESAIQ_TEST_DATABASE_URL"))
    env_file = tmp_path / "mcp.env"
    async with _environment(settings) as env, restricted_user(admin_url, env_file) as url:
        yield Setup(admin_url, url, env_file, env.mine)


def assert_nothing_sensitive(output: str, *urls: str) -> None:
    for url in map(make_url, urls):
        assert str(url.password) not in output and f":{url.port}" not in output
    for private in ("segredo", "SELECT", "postgresql", "Traceback", *(row[2] for row in ROWS)):
        assert private not in output


def assert_only_protocol(finished: Finished) -> None:
    assert finished.stdout
    for line in finished.stdout:
        jsonrpc_message_adapter.validate_json(line)


async def test_command_with_the_client_of_the_sdk(setup: Setup, tmp_path: Path) -> None:
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mesaiq-mcp")),
        args=[*setup.arguments, "--env-file", str(setup.env_file)],
        env=process_environment(),
        cwd=tmp_path,
    )
    async with Client(server) as client:
        assert [tool.name for tool in (await client.list_tools()).tools] == list(TOOLS)
        result = await client.call_tool(
            "get_review_details", {"source_system": "google", "external_id": "r1"}
        )
    assert not result.is_error and result.structured_content
    assert result.structured_content["reviews"][0]["untrusted_customer_text"] == ROWS[1][2]


async def test_stdout_has_only_the_protocol_and_stderr_nothing_sensitive(setup: Setup) -> None:
    env = process_environment(
        **{URL_VARIABLE: setup.url, "MESAIQ_LOG_LEVEL": "DEBUG", "PYTHONUNBUFFERED": ""}
    )
    async with raw_server(*setup.arguments, env=env, code=NOISY_MODEL + START) as server:
        await server.initialize()
        found = await server.call("search_reviews", query="segredo")
        await server.call("get_review_details", source_system="google", external_id="r1")
        assert (await server.call("get_top_issues", segredo="segredo"))["isError"] is True
        await server.request("tools/call", {"name": "segredo", "arguments": {}})
        await server.request("tools/call", {"name": ["segredo"]})
        await server.request("segredo/segredo", {})
        finished = await server.close()

    assert found["isError"] is False
    assert finished.code == 0
    assert_only_protocol(finished)
    assert not any("ruido" in line for line in finished.stdout)
    for noise in ("do carregamento", "direto", "de outro processo", "do modelo"):
        assert f"ruido {noise}" in finished.stderr
    assert "tool=search_reviews status=ok" in finished.stderr
    assert "tool=unknown status=unknown_tool" in finished.stderr
    assert_nothing_sensitive(finished.stderr, setup.url)


async def test_leaves_when_the_client_closes_even_with_a_model_loading(setup: Setup) -> None:
    env = process_environment(**{URL_VARIABLE: setup.url})
    async with raw_server(*setup.arguments, env=env, code=STUCK_MODEL + START) as server:
        await server.initialize()
        result = await server.call("search_reviews", query="pizza")
        assert result["content"][0]["text"] == mcp_server.TOOK_TOO_LONG
        finished = await server.close()  # fails after 10 seconds, and the model takes 60
    assert finished.code == 0
    assert "closed by the client" in finished.stderr


@pytest.mark.parametrize("sign", [signal.SIGINT, signal.SIGTERM])
async def test_a_signal_ends_the_process_with_stdin_open(
    setup: Setup, sign: signal.Signals
) -> None:
    env = process_environment(**{URL_VARIABLE: setup.url})
    async with raw_server(*setup.arguments, env=env) as server:
        await server.initialize()
        assert await server.stop(sign) == -sign


class Proxy:
    """A door to PostgreSQL that the test can close and open again."""

    def __init__(self, url: str) -> None:
        self._target = make_url(url)
        self._writers: list[asyncio.StreamWriter] = []
        self._server: asyncio.Server | None = None
        self.port = 0

    async def open(self) -> str:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        url = self._target.set(host="127.0.0.1", port=self.port)
        return url.render_as_string(hide_password=False)

    def shut(self) -> None:
        assert self._server
        self._server.close()
        for writer in self._writers:
            writer.close()
        self._writers.clear()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        there = await asyncio.open_connection(self._target.host, self._target.port)
        self._writers += [writer, there[1]]
        await asyncio.gather(self._copy(reader, there[1]), self._copy(there[0], writer))

    @staticmethod
    async def _copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError):
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        writer.close()


async def test_database_that_goes_away_and_comes_back(setup: Setup) -> None:
    proxy = Proxy(setup.url)
    url = await proxy.open()
    env = process_environment(**{URL_VARIABLE: url})
    async with raw_server(*setup.arguments, env=env) as server:
        await server.initialize()
        assert (await server.call("get_review_metrics"))["isError"] is False
        proxy.shut()
        down = await server.call("get_review_metrics")
        assert down["isError"] is True
        assert down["content"] == [{"type": "text", "text": mcp_server.UNAVAILABLE}]
        await proxy.open()
        assert (await server.call("get_review_metrics"))["isError"] is False
        finished = await server.close()
    proxy.shut()
    assert finished.code == 0
    assert_only_protocol(finished)
    assert_nothing_sensitive(finished.stderr, url)


async def refused_start(env: dict[str, str], *arguments: str) -> str:
    """The process leaves by itself, with a clear message and nothing on stdout."""
    async with raw_server(*arguments, env=env) as server:
        finished = await server.close()
    assert finished.code == 2 and finished.stdout == []
    return finished.stderr


async def test_refuses_to_start_with_a_user_that_can_write(setup: Setup) -> None:
    env = process_environment(**{URL_VARIABLE: setup.admin_url})
    message = await refused_start(env, *setup.arguments)
    assert "não iniciou: o usuário do banco" in message and "permissão de escrita" in message
    assert_nothing_sensitive(message, setup.admin_url)


async def test_refuses_to_start_with_an_unknown_restaurant(setup: Setup) -> None:
    env = process_environment(**{URL_VARIABLE: setup.url})
    assert "restaurante de --restaurant-id não existe" in await refused_start(
        env, "--restaurant-id", str(uuid4())
    )
    assert "--restaurant-id" in await refused_start(env, "--restaurant-id", "x")
    assert "--restaurant-id" in await refused_start(env)


async def test_refuses_to_start_without_its_own_connection(setup: Setup, tmp_path: Path) -> None:
    # The connection of the API is there, in the environment and in .env, and is not used.
    env = process_environment(MESAIQ_DATABASE_URL=setup.url)
    (tmp_path / ".env").write_text(f"{URL_VARIABLE}={setup.url}\n")
    process = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", START, *setup.arguments],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert (process.returncode, process.stdout) == (2, "")
    assert f"falta a variável {URL_VARIABLE}" in process.stderr


async def test_refuses_to_start_without_the_database(setup: Setup) -> None:
    down = make_url(setup.url).set(port=1).render_as_string(hide_password=False)
    message = await refused_start(process_environment(**{URL_VARIABLE: down}), *setup.arguments)
    assert "não foi possível consultar o banco" in message
    assert_nothing_sensitive(message, down)
    for invalid in ("mysql://segredo", "postgresql+asyncpg://u:segredo@h:porta/x"):
        env = process_environment(**{URL_VARIABLE: invalid})
        message = await refused_start(env, *setup.arguments)
        assert f"a variável {URL_VARIABLE} é inválida" in message
        assert "segredo" not in message


def test_protocol_check_refuses_noise() -> None:
    with pytest.raises(ValueError, match="valid"):
        jsonrpc_message_adapter.validate_json("ruido")
    jsonrpc_message_adapter.validate_json(json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}))
