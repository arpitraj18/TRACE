"""Application configuration.

Every setting is read from environment variables (or a `.env` file) so that no
credentials are ever hard-coded. `pydantic-settings` validates the types for us:
if you set `EMBEDDING_DIM=abc`, the application refuses to start with a clear error.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> parents[3] is the repository root (TRACE/).
REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = REPO_ROOT / "backend"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- General -----------------------------------------------------------
    app_name: str = "TRACE"
    environment: Literal["local", "demo", "test", "production"] = "local"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080"

    # --- Database ------------------------------------------------------------
    database_url: str = "postgresql+psycopg://trace:trace@localhost:5432/trace"

    # --- Background jobs -----------------------------------------------------
    # "redis": jobs are queued in Redis and executed by `python -m app.worker`.
    # "inline": jobs run in a background thread inside the API process (no Redis needed).
    job_backend: Literal["redis", "inline"] = "inline"
    redis_url: str = "redis://localhost:6379/0"

    # --- ML ------------------------------------------------------------------
    artifacts_dir: Path = BACKEND_ROOT / "app" / "ml" / "artifacts"
    evaluation_results_path: Path = REPO_ROOT / "evaluation" / "results" / "evaluation_results.json"
    # Which detector's anomalies are grouped into incidents.
    detection_method: Literal["isolation_forest", "statistical"] = "isolation_forest"
    statistical_window: int = 20
    statistical_threshold: float = 3.5

    # --- Telemetry simulator --------------------------------------------------
    step_seconds: int = 30

    # --- GenAI -----------------------------------------------------------------
    # "mock" needs no API key. "anthropic" and "openai" call hosted APIs.
    llm_provider: Literal["mock", "anthropic", "openai"] = "mock"
    llm_model: str = "claude-sonnet-5-5"
    llm_api_key: str = ""
    # Only used by the "openai" provider; any OpenAI-compatible endpoint works.
    llm_base_url: str = "https://api.openai.com/v1"
    llm_timeout_seconds: float = 90.0
    llm_max_tokens: int = 2500
    # Lower = more deterministic. Set to -1 to omit the parameter (some models reject it).
    llm_temperature: float = 0.2

    embedding_provider: Literal["mock", "openai"] = "mock"
    embedding_model: str = "text-embedding-3-small"
    embedding_api_key: str = ""
    embedding_base_url: str = "https://api.openai.com/v1"
    # Must match the vector column size. Changing it requires re-creating document_chunks.
    embedding_dim: int = Field(default=1536, ge=8, le=2000)

    runbooks_dir: Path = REPO_ROOT / "data" / "runbooks"
    chunk_size: int = 800
    chunk_overlap: int = 150
    retrieval_top_k: int = 6

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def llm_is_mock(self) -> bool:
        return self.llm_provider == "mock" or not self.llm_api_key

    @property
    def embeddings_are_mock(self) -> bool:
        return self.embedding_provider == "mock" or not self.embedding_api_key


@lru_cache
def get_settings() -> Settings:
    return Settings()
