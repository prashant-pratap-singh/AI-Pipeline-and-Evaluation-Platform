"""Environment-based configuration. No secrets are hardcoded; see .env.example."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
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

    # Upload restrictions.
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, gt=0)

    # Where original uploads are kept. Relative paths resolve against the working directory.
    storage_root: Path = Path("storage")

    # Extraction limits: bound the work a small but pathological file can cause.
    max_pdf_pages: int = Field(default=500, gt=0)
    max_extracted_chars: int = Field(default=5_000_000, gt=0)
    max_docx_xml_bytes: int = Field(default=50 * 1024 * 1024, gt=0)

    # Chunking, in characters. Overlap is capped at half the size so that a misconfiguration
    # cannot turn one document into millions of near-identical chunks.
    chunk_size: int = Field(default=1000, ge=100, le=20_000)
    chunk_overlap: int = Field(default=200, ge=0)

    # LLM providers. "deterministic" runs offline with no paid API access.
    llm_provider: Literal["deterministic", "gemini"] = "deterministic"
    gemini_api_key: SecretStr | None = None

    @model_validator(mode="after")
    def _overlap_at_most_half(self) -> Self:
        if self.chunk_overlap > self.chunk_size // 2:
            raise ValueError("chunk_overlap must be at most half of chunk_size")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
