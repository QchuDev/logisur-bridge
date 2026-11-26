from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration read from environment variables or from the `.env` file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # The Expreso Andino test API. Its default port (8000) is the one our own
    # backend uses, so run it on another one: `python3 expreso_api.py 9000`.
    expreso_base_url: str = "http://localhost:9000"
    expreso_api_key: str  # required: no default, so it never lives in the code


@lru_cache
def get_settings() -> Settings:
    return Settings()
