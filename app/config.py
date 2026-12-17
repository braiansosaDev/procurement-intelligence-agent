"""Application settings read from the environment and an optional ``.env`` file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    business_db_path: Path = Path("var/business.db")
    data_dir: Path = Path("data")


@lru_cache
def get_settings() -> Settings:
    return Settings()
