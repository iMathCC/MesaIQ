"""Unit tests for environment-driven application settings."""

import pytest
from pydantic import SecretStr, ValidationError

from mesaiq.config import Settings, get_settings


def test_settings_load_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MESAIQ_APP_NAME", "MesaIQ Test")
    monkeypatch.setenv("MESAIQ_ENVIRONMENT", "testing")
    monkeypatch.setenv("MESAIQ_LOG_LEVEL", "debug")
    monkeypatch.setenv(
        "MESAIQ_DATABASE_URL",
        "postgresql+asyncpg://user:super_secret@localhost:5433/db",
    )

    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.app_name == "MesaIQ Test"
    assert settings.environment == "testing"
    assert settings.log_level == "DEBUG"
    assert isinstance(settings.database_url, SecretStr)
    assert settings.database_url.get_secret_value().endswith("/db")


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MESAIQ_DATABASE_URL", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_database_url_requires_asyncpg_driver() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(  # type: ignore[call-arg]
            _env_file=None,
            database_url=SecretStr("postgresql://mesaiq:local_password@localhost:5433/mesaiq"),
        )

    assert "local_password" not in str(exc_info.value)


def test_invalid_log_level_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(  # type: ignore[call-arg]
            _env_file=None,
            database_url=SecretStr(
                "postgresql+asyncpg://mesaiq:local_password@localhost:5433/mesaiq"
            ),
            log_level="VERBOSE",
        )


def test_database_credentials_are_not_exposed(settings: Settings) -> None:
    assert "local_password" not in repr(settings)
    assert "local_password" not in str(settings.database_url)
    assert "local_password" not in settings.model_dump().__repr__()
    assert "local_password" in settings.database_url.get_secret_value()


def test_get_settings_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "MESAIQ_DATABASE_URL",
        "postgresql+asyncpg://mesaiq:local_password@localhost:5433/mesaiq",
    )

    first = get_settings()
    second = get_settings()

    assert first is second


def test_analysis_defaults_and_secret_api_key() -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url=SecretStr("postgresql+asyncpg://u:p@localhost/db"),
        gemini_api_key=SecretStr("abc"),
    )
    assert settings.analysis_provider_name == "gemini"
    assert settings.analysis_max_attempts == 3
    assert "abc" not in repr(settings)


def test_processing_timeout_must_exceed_llm_request_timeout() -> None:
    with pytest.raises(ValidationError, match="greater than"):
        Settings(  # type: ignore[call-arg]
            _env_file=None,
            database_url=SecretStr("postgresql+asyncpg://u:p@localhost/db"),
            llm_request_timeout_seconds=120,
            analysis_processing_timeout_seconds=60,
        )


def test_default_analysis_model_is_a_supported_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MESAIQ_ANALYSIS_MODEL_NAME", raising=False)

    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url=SecretStr("postgresql+asyncpg://user:pw@localhost:5433/db"),
    )

    assert settings.analysis_model_name == "gemini-3.5-flash-lite"


@pytest.mark.parametrize("key", ["", "   ", "\t\n"])
def test_a_blank_gemini_key_is_the_same_as_none(monkeypatch: pytest.MonkeyPatch, key: str) -> None:
    monkeypatch.setenv("MESAIQ_DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
    monkeypatch.setenv("MESAIQ_GEMINI_API_KEY", key)
    assert Settings(_env_file=None).gemini_api_key is None  # type: ignore[call-arg]


def test_a_gemini_key_is_kept_as_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MESAIQ_DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
    monkeypatch.setenv("MESAIQ_GEMINI_API_KEY", "abc")
    key = Settings(_env_file=None).gemini_api_key  # type: ignore[call-arg]
    assert key is not None
    assert key.get_secret_value() == "abc"
