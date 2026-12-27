"""Settings and logs of the MCP server, without a database."""

import logging
from pathlib import Path

import pytest

from mesaiq.mcp.cli import SafeFormatter, StartRefusedError, load_settings

URL = "postgresql+asyncpg://user:segredo@localhost:5433/mesaiq_test"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for name in ("MESAIQ_MCP_DATABASE_URL", "MESAIQ_ANALYSIS_MODEL_NAME", "MESAIQ_LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)


def test_reads_the_chosen_file_with_the_configuration_of_the_analysis(tmp_path: Path) -> None:
    file = tmp_path / "mcp.env"
    file.write_text(f"MESAIQ_MCP_DATABASE_URL={URL}\nMESAIQ_ANALYSIS_MODEL_NAME=outro\n")
    settings = load_settings(file)
    assert settings.mcp_database_url.get_secret_value() == URL
    assert (settings.analysis_model_name, settings.analysis_prompt_version) == ("outro", "v1")
    assert "segredo" not in repr(settings)


def test_never_uses_dotenv_nor_the_connection_of_the_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text(f"MESAIQ_MCP_DATABASE_URL={URL}\n")
    monkeypatch.setenv("MESAIQ_DATABASE_URL", URL)
    with pytest.raises(StartRefusedError, match="falta a variável MESAIQ_MCP_DATABASE_URL"):
        load_settings(None)


def test_invalid_settings_are_named_without_their_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(StartRefusedError, match="não existe"):
        load_settings(tmp_path / "nada.env")
    monkeypatch.setenv("MESAIQ_MCP_DATABASE_URL", "segredo")
    with pytest.raises(StartRefusedError, match="MESAIQ_MCP_DATABASE_URL é inválida") as error:
        load_settings(None)
    assert "segredo" not in str(error.value)


def test_messages_of_libraries_are_hidden() -> None:
    formatter = SafeFormatter("%(name)s %(message)s")
    try:
        raise ValueError("segredo")
    except ValueError as exc:
        info = (type(exc), exc, exc.__traceback__)
    library = logging.LogRecord("mcp.server", logging.ERROR, "", 1, "bad %s", ("segredo",), info)
    ours = logging.LogRecord("mesaiq.mcp.cli", logging.INFO, "", 1, "ready", (), None)
    assert formatter.format(library) == "mcp.server message hidden (ValueError)"
    assert formatter.format(ours) == "mesaiq.mcp.cli ready"
