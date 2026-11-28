"""Configuration that changes with the deployment: it comes from environment variables.

What is the same in every deployment (business data) is in `rules.py`.
"""
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Read from environment variables or from the `.env` file. `DB_PATH` sets `db_path`, etc."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # The Expreso Andino test API. Its default port (8000) is the one our own
    # backend uses, so run it on another one: `python3 expreso_api.py 9000`.
    expreso_base_url: str = "http://localhost:9000"
    expreso_api_key: str  # required: no default, so it never lives in the code
    expreso_timeout_seconds: float = 10.0
    expreso_max_attempts: int = 3  # requests made for one call, retries included
    expreso_backoff_seconds: float = 0.5  # wait before the first retry; doubles on each one

    db_path: Path = Path("data/logisur.db")

    # Origins a browser may call the API from. In the environment: comma separated.
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
