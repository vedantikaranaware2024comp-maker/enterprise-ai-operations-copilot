"""Centralized configuration and startup validation."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env", override=False)


def _is_placeholder_key(value: Optional[str]) -> bool:
    if not value:
        return True
    cleaned = value.strip()
    if not cleaned:
        return True
    lowered = cleaned.lower()
    return (
        "your_" in lowered
        or "placeholder" in lowered
        or "example" in lowered
        or cleaned in {"changeme", "none", "null"}
    )


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="Enterprise AI Operations Copilot", alias="APP_NAME")
    app_env: str = Field(default="development", alias="APP_ENV")

    llm_provider: str = Field(default="auto", alias="LLM_PROVIDER")
    groq_api_key: Optional[str] = Field(default=None, alias="GROQ_API_KEY")
    groq_model: str = Field(default="openai/gpt-oss-120b", alias="GROQ_MODEL")
    llm_temperature: float = Field(default=0.0, alias="LLM_TEMPERATURE")
    llm_timeout_seconds: int = Field(default=30, alias="LLM_TIMEOUT_SECONDS")
    llm_max_retries: int = Field(default=2, alias="LLM_MAX_RETRIES")

    database_url: str = Field(
        default=f"sqlite:///{(BASE_DIR / 'data' / 'storage' / 'copilot.db').as_posix()}",
        alias="DATABASE_URL",
    )
    chroma_persist_dir: str = Field(
        default=(BASE_DIR / "data" / "storage" / "chroma").as_posix(),
        alias="CHROMA_PERSIST_DIR",
    )
    chroma_collection_name: str = Field(
        default="enterprise_docs",
        alias="CHROMA_COLLECTION_NAME",
    )

    rag_chunk_size: int = Field(default=800, alias="RAG_CHUNK_SIZE")
    rag_chunk_overlap: int = Field(default=150, alias="RAG_CHUNK_OVERLAP")
    rag_top_k: int = Field(default=4, alias="RAG_TOP_K")

    sql_query_timeout_seconds: float = Field(default=5.0, alias="SQL_QUERY_TIMEOUT_SECONDS")
    sql_max_rows: int = Field(default=200, alias="SQL_MAX_ROWS")
    max_agent_steps: int = Field(default=6, alias="MAX_AGENT_STEPS")

    session_secret: str = Field(
        default_factory=lambda: os.environ.get("SESSION_SECRET") or secrets.token_hex(32),
        alias="SESSION_SECRET",
    )
    log_dir: str = Field(
        default=(BASE_DIR / "data" / "storage" / "logs").as_posix(),
        alias="LOG_DIR",
    )

    def has_valid_groq_key(self) -> bool:
        return not _is_placeholder_key(self.groq_api_key)

    def resolved_llm_provider(self) -> str:
        mode = (self.llm_provider or "auto").strip().lower()
        if mode == "mock":
            return "mock"
        if mode == "groq":
            return "groq"
        if mode == "fallback":
            return "fallback"
        if mode == "auto":
            return "groq" if self.has_valid_groq_key() else "fallback"
        return "invalid"


DEPRECATED_GROQ_MODELS = {"llama-3.3-70b-versatile", "llama3-70b-8192", "llama3-8b-8192", "mixtral-8x7b-32768"}


def get_provider_diagnostics(settings: Optional[Settings] = None) -> Dict[str, Any]:
    """Return non-sensitive LLM provider and model diagnostics for the UI/logs."""
    cfg = settings or get_settings()
    resolved = cfg.resolved_llm_provider()
    if resolved == "groq":
        active_model = cfg.groq_model
    elif resolved == "mock":
        active_model = "mock-test-llm"
    elif resolved == "fallback":
        active_model = "deterministic-rules-v1"
    else:
        active_model = "unknown"

    return {
        "configured_mode": (cfg.llm_provider or "auto").strip().lower(),
        "active_provider": resolved,
        "active_model": active_model,
        "has_groq_key": cfg.has_valid_groq_key(),
        "is_fallback": resolved in {"fallback", "mock"},
        "timeout_seconds": cfg.llm_timeout_seconds,
        "max_retries": cfg.llm_max_retries,
    }


@dataclass
class ConfigStatus:
    """Result of startup configuration validation."""

    is_valid: bool
    active_llm_provider: str
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


def get_settings() -> Settings:
    """Return a fresh Settings instance."""
    return Settings()


def ensure_runtime_directories(settings: Settings) -> None:
    """Create local data/storage directories needed at runtime."""
    Path(settings.chroma_persist_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.log_dir).mkdir(parents=True, exist_ok=True)
    if settings.database_url.startswith("sqlite:///"):
        db_path = Path(settings.database_url.replace("sqlite:///", "", 1))
        db_path.parent.mkdir(parents=True, exist_ok=True)


def validate_startup_config(settings: Optional[Settings] = None, require_live_llm: bool = False) -> ConfigStatus:
    """Validate configuration and environment variables without exposing secrets."""
    cfg = settings or get_settings()
    warnings: List[str] = []
    errors: List[str] = []

    ensure_runtime_directories(cfg)

    if cfg.rag_chunk_overlap >= cfg.rag_chunk_size:
        errors.append("RAG_CHUNK_OVERLAP must be smaller than RAG_CHUNK_SIZE.")
    if cfg.sql_max_rows <= 0 or cfg.sql_max_rows > 1000:
        errors.append("SQL_MAX_ROWS must be between 1 and 1000.")
    if cfg.max_agent_steps < 2 or cfg.max_agent_steps > 20:
        errors.append("MAX_AGENT_STEPS must be between 2 and 20.")

    provider = cfg.resolved_llm_provider()
    if provider == "invalid":
        errors.append(
            f"Unsupported LLM_PROVIDER '{cfg.llm_provider}'. Allowed: auto, groq, fallback, mock."
        )
    elif provider == "groq":
        if not cfg.has_valid_groq_key():
            msg = (
                "GROQ_API_KEY is missing or still set to a placeholder. "
                "Generate a key at https://console.groq.com/keys and set it in .env."
            )
            if require_live_llm or (cfg.llm_provider or "").strip().lower() == "groq":
                errors.append(msg)
            else:
                warnings.append(msg)
        if not (cfg.groq_model or "").strip():
            errors.append("GROQ_MODEL cannot be empty when Groq provider is selected.")
        elif cfg.groq_model.strip() in DEPRECATED_GROQ_MODELS:
            warnings.append(
                f"Configured GROQ_MODEL '{cfg.groq_model}' is deprecated on Groq; "
                "recommended model is 'openai/gpt-oss-120b'."
            )
    elif provider == "fallback":
        msg = (
            "GROQ_API_KEY is not configured; running in deterministic Local Fallback Mode. "
            "Set GROQ_API_KEY in .env to enable live Groq LLM inference."
        )
        if require_live_llm:
            errors.append(msg)
        else:
            warnings.append(msg)

    return ConfigStatus(
        is_valid=len(errors) == 0,
        active_llm_provider=provider,
        warnings=warnings,
        errors=errors,
    )
