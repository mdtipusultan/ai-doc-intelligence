from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "AI-Powered Document Intelligence System"
    app_env: str = "development"
    app_debug: bool = False
    api_prefix: str = "/api/v1"
    api_key: Optional[str] = None
    max_upload_mb: int = 100
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Storage
    upload_dir: str = "./data/uploads"

    # Database
    database_url: str = "sqlite:///./data/docintel.db"

    # Queue / Worker
    redis_url: str = "redis://localhost:6379/0"
    use_inprocess_worker: bool = True

    # OCR & Ingestion
    ocr_engine: str = "auto"  # auto | rapidocr | tesseract
    pdf_stream_batch_size: int = 25
    pdf_max_pages: int = 2000
    ingestion_workers: int = 4
    ocr_min_text_chars_per_page: int = 40
    ocr_render_dpi: int = 200

    # LLM Extraction
    llm_provider: str = "auto"  # auto | gemini | openai | ollama | heuristic
    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    llm_timeout_seconds: float = 45.0

    # Embeddings & Search
    embedding_provider: str = "auto"  # auto | gemini | openai | ollama | local_hash
    embedding_dim: int = 384

    # Validation tolerances
    amount_tolerance: float = 0.02

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def upload_path(self) -> Path:
        p = Path(self.upload_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")


@lru_cache
def get_settings() -> Settings:
    return Settings()
