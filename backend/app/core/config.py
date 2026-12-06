"""Environment-based configuration. No secrets are hardcoded; see .env.example."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="AIPEP_", extra="ignore")

    app_name: str = "AI Pipeline and Evaluation Platform"
    environment: Literal["local", "test", "production"] = "local"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+psycopg://aipep:aipep@localhost:5432/aipep"
    db_connect_timeout_s: int = 5
    redis_url: str | None = None

    # Optional shared API key. When unset, auth is disabled (local development only).
    api_key: SecretStr | None = None
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Upload restrictions (enforced in the ingestion phase).
    max_upload_bytes: int = 10 * 1024 * 1024

    # LLM providers. "deterministic" runs offline with no paid API access.
    llm_provider: Literal["deterministic", "gemini"] = "deterministic"
    gemini_api_key: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
