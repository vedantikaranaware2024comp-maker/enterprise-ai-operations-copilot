"""Optional live Groq integration smoke test (runs only when RUN_LIVE_GROQ_TESTS=1)."""

from __future__ import annotations

import os

import pytest

from app.agents.copilot_graph import CopilotOrchestrator
from app.auth.security import UserContext
from app.core.config import get_settings
from app.database.etl import seed_database
from app.rag.pipeline import PersistentRAGPipeline
from app.services.llm import GroqLLMClient


@pytest.mark.live_groq
def test_live_groq_smoke_end_to_end() -> None:
    if os.environ.get("RUN_LIVE_GROQ_TESTS") != "1":
        pytest.skip("Set RUN_LIVE_GROQ_TESTS=1 to run live Groq integration test.")

    cfg = get_settings()
    if not cfg.has_valid_groq_key():
        pytest.skip("GROQ_API_KEY is not configured in .env.")

    seed_database(cfg)
    client = GroqLLMClient(cfg)
    resp = client.generate("Reply with one word.", "Say OK.")
    assert resp.provider == "groq"
    assert resp.model == cfg.groq_model
    assert resp.is_fallback is False
    assert resp.content

    rag = PersistentRAGPipeline(cfg)
    if rag.count_chunks() == 0:
        rag.ingest_directory()

    orch = CopilotOrchestrator(settings=cfg, llm_client=client, rag_pipeline=rag)
    hr_user = UserContext(3, "priya.nair", "Priya Nair", "hr", 1472, 3)

    rag_out = orch.run("How many Casual Leave days do employees get per year?", hr_user)
    assert rag_out["intent"] == "rag"
    assert rag_out["is_fallback_mode"] is False
    assert rag_out["verification_passed"] is True

    import time
    time.sleep(3)
    db_out = orch.run("How many projects are currently In Progress?", hr_user)
    assert db_out["intent"] == "database"
    assert db_out["is_fallback_mode"] is False
    assert db_out["verification_passed"] is True
