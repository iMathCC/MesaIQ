"""The restricted user, and the real process of the MCP server, for the tests."""

import asyncio
import json
import os
import signal
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from sqlalchemy.ext.asyncio import create_async_engine

from mesaiq.infrastructure.database.read_only_role import (
    URL_VARIABLE,
    role_name,
    setup_read_only_role,
)

ROLE = role_name("mesaiq_test")
START = "from mesaiq.mcp.cli import main; main()"


async def run_as_admin(url: str, *statements: str) -> None:
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        for statement in statements:
            await connection.exec_driver_sql(statement)
    await engine.dispose()


@asynccontextmanager
async def restricted_user(admin_url: str, env_file: Path) -> AsyncIterator[str]:
    """The user that the setup command creates. Yields its connection."""
    try:
        await setup_read_only_role(admin_url, "mesaiq_test", env_file)
        yield str(dotenv_values(env_file)[URL_VARIABLE])
    finally:
        await run_as_admin(admin_url, f"DROP OWNED BY {ROLE}", f"DROP ROLE {ROLE}")


def process_environment(**variables: str) -> dict[str, str]:
    """Only what is given: neither the connection of the API nor the key of Gemini."""
    kept = {k: v for k in ("PATH", "HOME", "PYTHONPATH") if (v := os.environ.get(k)) is not None}
    return kept | variables


@dataclass
class Finished:
    code: int
    stdout: list[str]
    stderr: str


class RawServer:
    """The process, spoken to with raw lines, to see every byte of its stdout."""

    def __init__(self, process: asyncio.subprocess.Process) -> None:
        self._process = process
        self._lines: list[str] = []
        self._id = 0

    async def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        assert self._process.stdout
        while line := (await asyncio.wait_for(self._process.stdout.readline(), 20)).decode():
            self._lines.append(line)
            message: dict[str, Any] = json.loads(line)
            if message.get("id") == self._id:
                return message
        raise AssertionError("the server closed stdout")

    async def call(self, name: str, **arguments: Any) -> dict[str, Any]:
        response = await self.request("tools/call", {"name": name, "arguments": arguments})
        result: dict[str, Any] = response["result"]
        return result

    async def initialize(self) -> None:
        client = {"name": "test", "version": "1"}
        await self.request(
            "initialize",
            {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client},
        )
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    async def stop(self, sign: signal.Signals) -> int:
        """Send a signal, with stdin still open."""
        self._process.send_signal(sign)
        return await asyncio.wait_for(self._process.wait(), 5)

    async def close(self) -> Finished:
        """Close stdin, as a client does, and wait for the process to leave by itself."""
        stdout, stderr = await asyncio.wait_for(self._process.communicate(), 10)
        self._lines += stdout.decode().splitlines()
        return Finished(self._process.returncode or 0, self._lines, stderr.decode())

    def _send(self, message: dict[str, Any]) -> None:
        assert self._process.stdin
        self._process.stdin.write((json.dumps(message) + "\n").encode())


@asynccontextmanager
async def raw_server(
    *arguments: str, env: dict[str, str], code: str = START
) -> AsyncIterator[RawServer]:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        code,
        *arguments,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        limit=2**20,
    )
    try:
        yield RawServer(process)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
