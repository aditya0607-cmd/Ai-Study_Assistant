"""Application settings loaded from environment variables and backend/.env."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "AI Study Assistant"
    app_version: str = "0.1.0"
    environment: str = "development"
    api_prefix: str = "/api"
    host: str = "127.0.0.1"
    port: int = 8000

    database_url: str = (
        f"sqlite+aiosqlite:///{(BACKEND_DIR / 'data' / 'study.db').as_posix()}"
    )
    storage_dir: Path = BACKEND_DIR / "data" / "uploads"
    max_upload_mb: int = 20
    max_extracted_chars: int = 5_000_000

    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    nvidia_api_key: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    llm_model_main: str = "mistralai/mistral-large-4-1t-a52b"
    llm_model_fast: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    llm_model_fallback: str = "minimaxai/minimax-m3.1-flash"
    embed_model: str = "nvidia/nemotron-3.5-embed-1b"

    llm_max_requests_per_minute: int = 30
    llm_max_concurrency: int = 3
    llm_max_attempts: int = 4
    llm_retry_base_seconds: float = 1.0
    llm_request_timeout_seconds: float = 120.0
    llm_connect_timeout_seconds: float = 10.0
    # Reasoning models can stream hidden reasoning for minutes before any
    # visible text. If that happens, give up and use the fallback model.
    llm_stream_first_token_timeout_seconds: float = 60.0

    chunk_target_tokens: int = 800
    chunk_overlap_tokens: int = 100
    retrieval_top_k: int = 8
    retrieval_min_score: float = 0.2
    explain_max_tokens: int = 6000
    summary_map_threshold_tokens: int = 12000
    summary_map_batch_tokens: int = 8000
    summary_prompt_version: str = "v1"
    chat_history_limit: int = 12
    quiz_context_tokens: int = 12000
    embed_batch_max_items: int = 16
    embed_batch_token_budget: int = 6000
    viva_max_turns: int = 20
    title_max_chars: int = 60

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("storage_dir", mode="before")
    @classmethod
    def resolve_storage_dir(cls, value: object) -> Path:
        path = Path(str(value)).expanduser()
        return path if path.is_absolute() else (BACKEND_DIR / path).resolve()

    @property
    def key_configured(self) -> bool:
        return bool(self.nvidia_api_key.strip())

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
