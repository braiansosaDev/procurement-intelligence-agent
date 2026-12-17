"""Application settings read from the environment and an optional ``.env`` file."""

from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigurationError(Exception):
    """Raised when a required setting is missing. Messages are user-facing, in Spanish."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    business_db_path: Path = Path("var/business.db")
    checkpoints_db_path: Path = Path("var/checkpoints.db")
    data_dir: Path = Path("data")

    openai_api_key: SecretStr | None = None
    openai_model: str | None = None
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 2

    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"

    max_tool_rounds: int = 6
    max_replans: int = 2
    tool_max_retries: int = 2
    tool_retry_backoff_seconds: float = 0.5
    recursion_limit: int = 40
    fault_injection: str = ""
    app_version: str = "0.1.0"

    @field_validator(
        "openai_api_key",
        "openai_model",
        "langfuse_public_key",
        "langfuse_secret_key",
        mode="before",
    )
    @classmethod
    def _blank_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
