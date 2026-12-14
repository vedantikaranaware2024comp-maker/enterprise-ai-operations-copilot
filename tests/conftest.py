"""Shared pytest fixtures creating isolated temp DB and ChromaDB instances."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.auth.security import UserContext
from app.core.config import BASE_DIR, Settings
from app.database.etl import seed_database
from app.database.session import _ENGINE_CACHE
from app.rag.pipeline import PersistentRAGPipeline
from app.services.llm import MockLLMClient


@pytest.fixture()
def isolated_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "AdminTest#2026")
    monkeypatch.setenv("BOOTSTRAP_DEMO_PASSWORD", "DemoTest#2026")
    db_file = tmp_path / "test_copilot.db"
    chroma_dir = tmp_path / "chroma"
    log_dir = tmp_path / "logs"

    cfg = Settings(
        LLM_PROVIDER="mock",
        GROQ_API_KEY="",
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        CHROMA_PERSIST_DIR=chroma_dir.as_posix(),
        CHROMA_COLLECTION_NAME="test_enterprise_docs",
        LOG_DIR=log_dir.as_posix(),
        SESSION_SECRET="pytest-session-secret-key",
    )
    seed_database(cfg, load_large_analytics=False)
    yield cfg
    _ENGINE_CACHE.pop(cfg.database_url, None)


@pytest.fixture()
def seeded_rag(isolated_settings: Settings) -> PersistentRAGPipeline:
    rag = PersistentRAGPipeline(isolated_settings)
    doc_dir = BASE_DIR / "data" / "documents"
    for md_file in sorted(doc_dir.glob("*.md")):
        rag.ingest_file(md_file)
    return rag


@pytest.fixture()
def user_contexts(isolated_settings: Settings) -> dict[str, UserContext]:
    from sqlalchemy import select
    from app.database.models import User
    from app.database.session import get_session

    with get_session(isolated_settings) as session:
        rows = session.scalars(select(User)).all()
        return {
            u.role.lower(): UserContext(
                user_id=u.id,
                username=u.username,
                display_name=u.display_name,
                role=u.role.lower(),
                employee_id=u.employee_id,
                department_id=u.department_id,
            )
            for u in rows
        }


@pytest.fixture()
def mock_llm() -> MockLLMClient:
    return MockLLMClient()
