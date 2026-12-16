"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated settings for the PatchPilot backend."""

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )
    # Phase 4: Hybrid retrieval
    embedding_model_name: str = "sentence-transformers/all-MiniLM-L6-v2"
    chroma_persist_directory: str = "data/chroma"
    embedding_batch_size: int = Field(default=32, gt=0)
    embedding_device: str = "cpu"
    app_env: str = "development"
    github_token: str | None = None
    groq_api_key: str | None = None
    groq_model: str | None = None
    repository_root: str = "data/repositories"
    workspace_root: str = "data/workspaces"
    database_url: str
    redis_url: str = "redis://redis:6379/0"
    celery_task_max_retries: int = Field(default=2, ge=0, le=5)
    request_timeout_seconds: int = Field(default=20, gt=0)
    llm_timeout_seconds: int = Field(default=45, gt=0)
    max_repair_attempts: int = Field(default=2, gt=0)
    max_repository_files: int = Field(default=5000, gt=0)
    max_chunks_per_file: int = Field(default=20, gt=0)
    max_retrieval_candidates: int = Field(default=100, gt=0)
    max_retrieved_files: int = Field(default=5, gt=0)
    max_file_bytes: int = Field(default=200000, gt=0)
    max_context_chars: int = Field(default=30000, gt=0)
    max_patch_files: int = Field(default=10, gt=0)
    max_patch_bytes: int = Field(default=200000, gt=0)
    sandbox_timeout_seconds: int = Field(default=120, gt=0)
    max_request_body_bytes: int = Field(default=65536, gt=0)
    cors_allowed_origins: str = ""

    @field_validator("app_env", "repository_root", "workspace_root", "database_url")
    @classmethod
    def require_non_empty(cls, value: str) -> str:
        """Reject blank values for settings that identify runtime resources."""

        if not value.strip():
            raise ValueError("setting must not be empty")
        return value


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide validated settings instance."""

    return Settings()
