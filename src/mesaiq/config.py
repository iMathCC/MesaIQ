"""Centralized application settings loaded from environment variables."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _async_url(value: SecretStr, variable: str) -> SecretStr:
    if not value.get_secret_value().startswith("postgresql+asyncpg://"):
        raise ValueError(f"{variable} must start with postgresql+asyncpg://")
    return value


class CommonSettings(BaseSettings):
    """What the API and the MCP server share. Reads ``MESAIQ_*`` variables.

    Secrets are wrapped in :class:`~pydantic.SecretStr` so they are not rendered in logs or
    error messages.
    """

    model_config = SettingsConfigDict(
        env_prefix="MESAIQ_",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )

    log_level: str = "INFO"
    # The active AI configuration, which defines the "current" analysis of a review.
    analysis_provider_name: str = "gemini"
    analysis_model_name: str = "gemini-3.5-flash-lite"
    analysis_prompt_version: str = "v1"

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        """Normalize the log level to the format accepted by logging."""
        normalized = value.upper()
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"}
        if normalized not in allowed:
            raise ValueError(f"Invalid log level: {value!r}")
        return normalized


class McpSettings(CommonSettings):
    """Configuration of the MCP server.

    It never reads ``.env`` nor falls back to the connection of the API, which can write.
    """

    mcp_database_url: SecretStr

    @field_validator("mcp_database_url")
    @classmethod
    def validate_mcp_database_url(cls, value: SecretStr) -> SecretStr:
        """Ensure the async PostgreSQL driver is used."""
        return _async_url(value, "MESAIQ_MCP_DATABASE_URL")


class Settings(CommonSettings):
    """Configuration of the API, from the environment and, when present, a local ``.env``."""

    model_config = SettingsConfigDict(env_file=".env")

    app_name: str = "MesaIQ"
    environment: str = "development"
    database_url: SecretStr
    max_upload_size_bytes: int = 10 * 1024 * 1024  # 10 MB limit for uploads
    import_processing_timeout_seconds: int = Field(default=900, gt=0)
    ui_enabled: bool = False  # the page at /app, which also needs the "ui" extra

    # --- AI analysis ---
    gemini_api_key: SecretStr | None = None
    analysis_max_attempts: int = Field(default=3, ge=1)
    analysis_batch_limit: int = Field(default=20, ge=1, le=100)
    llm_request_timeout_seconds: float = Field(default=60.0, gt=0)
    analysis_processing_timeout_seconds: int = Field(default=300, gt=0)

    # --- Check of the meaning of the answers (measured in evals/support/REPORT.md) ---
    support_check_enabled: bool = True
    support_check_model_name: str = ""  # empty: the same model that writes the answers

    @property
    def support_model_name(self) -> str:
        """The model that checks the answers."""
        return self.support_check_model_name or self.analysis_model_name

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        """Ensure the async PostgreSQL driver is used."""
        return _async_url(value, "MESAIQ_DATABASE_URL")

    @field_validator("gemini_api_key")
    @classmethod
    def blank_key_is_no_key(cls, value: SecretStr | None) -> SecretStr | None:
        """``MESAIQ_GEMINI_API_KEY=`` in the ``.env`` means that there is no key."""
        return value if value and value.get_secret_value().strip() else None

    @model_validator(mode="after")
    def validate_analysis_timeouts(self) -> "Settings":
        """The abandonment timeout must exceed the LLM request timeout with margin."""
        if self.analysis_processing_timeout_seconds <= self.llm_request_timeout_seconds:
            raise ValueError(
                "MESAIQ_ANALYSIS_PROCESSING_TIMEOUT_SECONDS must be greater than "
                "MESAIQ_LLM_REQUEST_TIMEOUT_SECONDS"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return a cached settings instance for the current process."""
    # pydantic-settings fills required fields from environment variables.
    return Settings()  # type: ignore[call-arg]
