"""Unit tests for Groq model config, error classification, retries, diagnostics, and fallback SQL."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agents.copilot_graph import CopilotOrchestrator
from app.core.config import BASE_DIR, Settings, get_provider_diagnostics, validate_startup_config
from app.core.exceptions import LLMProviderError
from app.database.sql_guard import execute_safe_sql
from app.services.llm import (
    GroqLLMClient,
    LocalFallbackLLMClient,
    classify_groq_error,
    get_llm_client,
)


class _FakeHTTPStatusError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


def test_default_model_and_env_example_use_gpt_oss_120b(tmp_path: Path) -> None:
    cfg = Settings(
        GROQ_API_KEY="",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'm.db').as_posix()}",
        CHROMA_PERSIST_DIR=(tmp_path / "c").as_posix(),
        LOG_DIR=(tmp_path / "l").as_posix(),
    )
    assert cfg.groq_model == "openai/gpt-oss-120b"
    env_example = (BASE_DIR / ".env.example").read_text(encoding="utf-8")
    assert "GROQ_MODEL=openai/gpt-oss-120b" in env_example
    assert "llama-3.3-70b-versatile" not in env_example


def test_deprecated_model_triggers_warning_and_diagnostics(tmp_path: Path) -> None:
    cfg = Settings(
        LLM_PROVIDER="groq",
        GROQ_API_KEY="gsk_fakevalidformat123456",
        GROQ_MODEL="llama-3.3-70b-versatile",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'd.db').as_posix()}",
        CHROMA_PERSIST_DIR=(tmp_path / "c").as_posix(),
        LOG_DIR=(tmp_path / "l").as_posix(),
    )
    status = validate_startup_config(cfg)
    assert any("deprecated" in w.lower() for w in status.warnings)
    diag = get_provider_diagnostics(cfg)
    assert diag["active_provider"] == "groq"
    assert diag["active_model"] == "llama-3.3-70b-versatile"
    assert diag["has_groq_key"] is True
    assert "gsk_" not in str(diag)


def test_explicit_groq_mode_never_silently_falls_back(tmp_path: Path) -> None:
    cfg = Settings(
        LLM_PROVIDER="groq",
        GROQ_API_KEY="",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'g.db').as_posix()}",
        CHROMA_PERSIST_DIR=(tmp_path / "c").as_posix(),
        LOG_DIR=(tmp_path / "l").as_posix(),
    )
    with pytest.raises(LLMProviderError) as exc_info:
        get_llm_client(cfg, allow_fallback_on_error=True)
    assert exc_info.value.status_code == 401


def test_auto_mode_selects_expected_provider(tmp_path: Path) -> None:
    no_key_cfg = Settings(
        LLM_PROVIDER="auto",
        GROQ_API_KEY="",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'a1.db').as_posix()}",
        CHROMA_PERSIST_DIR=(tmp_path / "c1").as_posix(),
        LOG_DIR=(tmp_path / "l1").as_posix(),
    )
    assert isinstance(get_llm_client(no_key_cfg), LocalFallbackLLMClient)

    with_key_cfg = Settings(
        LLM_PROVIDER="auto",
        GROQ_API_KEY="gsk_testkey1234567890",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'a2.db').as_posix()}",
        CHROMA_PERSIST_DIR=(tmp_path / "c2").as_posix(),
        LOG_DIR=(tmp_path / "l2").as_posix(),
    )
    client = get_llm_client(with_key_cfg)
    assert isinstance(client, GroqLLMClient)
    assert client.model_name == "openai/gpt-oss-120b"


@pytest.mark.parametrize(
    "status_code,msg",
    [
        (400, "Bad request parameters"),
        (401, "Invalid API key gsk_supersecret123456"),
        (403, "Forbidden tier access"),
        (404, "model_not_found: deprecated model"),
    ],
)
def test_non_retryable_errors_do_not_retry_and_redact_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status_code: int, msg: str
) -> None:
    cfg = Settings(
        LLM_PROVIDER="groq",
        GROQ_API_KEY="gsk_supersecret123456",
        LLM_MAX_RETRIES=2,
        DATABASE_URL=f"sqlite:///{(tmp_path / 'nr.db').as_posix()}",
        CHROMA_PERSIST_DIR=(tmp_path / "c").as_posix(),
        LOG_DIR=(tmp_path / "l").as_posix(),
    )
    client = GroqLLMClient(cfg)
    call_count = {"n": 0}

    def _fail(_messages):
        call_count["n"] += 1
        raise _FakeHTTPStatusError(msg, status_code)

    monkeypatch.setattr(client, "_client", SimpleNamespace(invoke=_fail))
    monkeypatch.setattr("app.services.llm.time.sleep", lambda _s: None)

    with pytest.raises(LLMProviderError) as exc_info:
        client.generate("system", "user")

    assert call_count["n"] == 1
    assert exc_info.value.retryable is False
    assert exc_info.value.status_code == status_code
    assert "gsk_supersecret123456" not in str(exc_info.value)


def test_transient_rate_limit_and_server_errors_retry_with_backoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = Settings(
        LLM_PROVIDER="groq",
        GROQ_API_KEY="gsk_testkey1234567890",
        LLM_MAX_RETRIES=2,
        DATABASE_URL=f"sqlite:///{(tmp_path / 'rt.db').as_posix()}",
        CHROMA_PERSIST_DIR=(tmp_path / "c").as_posix(),
        LOG_DIR=(tmp_path / "l").as_posix(),
    )
    client = GroqLLMClient(cfg)
    sleeps: list[float] = []
    monkeypatch.setattr("app.services.llm.time.sleep", lambda s: sleeps.append(s))

    # 1. Recover after 429 + 503
    attempts = {"n": 0}

    def _flaky(_messages):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise _FakeHTTPStatusError("Rate limit exceeded", 429)
        if attempts["n"] == 2:
            raise _FakeHTTPStatusError("Service unavailable", 503)
        return SimpleNamespace(
            content="Live Groq response OK",
            usage_metadata={"input_tokens": 12, "output_tokens": 5},
        )

    monkeypatch.setattr(client, "_client", SimpleNamespace(invoke=_flaky))
    resp = client.generate("sys", "usr")
    assert resp.content == "Live Groq response OK"
    assert resp.provider == "groq"
    assert resp.model == "openai/gpt-oss-120b"
    assert resp.is_fallback is False
    assert attempts["n"] == 3
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0] * 0.9

    # 2. Exhausted TimeoutError raises retryable LLMProviderError
    monkeypatch.setattr(
        client,
        "_client",
        SimpleNamespace(invoke=lambda _m: (_ for _ in ()).throw(TimeoutError("timed out"))),
    )
    with pytest.raises(LLMProviderError) as exc_info:
        client.generate("sys", "usr")
    assert exc_info.value.retryable is True


def test_orchestrator_disclosed_fallback_vs_explicit_groq_failure(
    isolated_settings: Settings, seeded_rag, user_contexts, monkeypatch: pytest.MonkeyPatch
) -> None:
    hr = user_contexts["hr"]

    class _RateLimitedGroq:
        provider_name = "groq"
        model_name = "openai/gpt-oss-120b"
        is_fallback = False

        def generate(self, _s: str, _u: str):
            raise LLMProviderError("Rate limit", status_code=429, retryable=True, category="rate_limit")

    # Auto mode: transient 429 activates disclosed fallback
    auto_cfg = isolated_settings.model_copy(update={"llm_provider": "auto"})
    orch_auto = CopilotOrchestrator(settings=auto_cfg, llm_client=_RateLimitedGroq(), rag_pipeline=seeded_rag)
    out_auto = orch_auto.run("How many projects are in the database?", hr)
    assert out_auto["is_fallback_mode"] is True
    assert out_auto["fallback_notice"] is not None
    assert "Disclosed Local Fallback" in out_auto["fallback_notice"] or "disclosed" in out_auto["fallback_notice"].lower()

    # Explicit groq mode: must NOT silently fall back
    groq_cfg = isolated_settings.model_copy(update={"llm_provider": "groq"})
    orch_groq = CopilotOrchestrator(settings=groq_cfg, llm_client=_RateLimitedGroq(), rag_pipeline=seeded_rag)
    out_groq = orch_groq.run("How many projects are in the database?", hr)
    assert out_groq["intent"] == "provider_error"
    assert out_groq["verification_passed"] is False


def test_all_fallback_sql_queries_execute_against_real_schema(
    isolated_settings: Settings, user_contexts
) -> None:
    fb = LocalFallbackLLMClient()
    hr = user_contexts["hr"]
    emp = user_contexts["employee"]

    prompts = [
        "Show employee attrition by department",
        "List departments and budgets",
        "How many employees are on each project?",
        "Show leave requests by status",
        "Show customer support tickets and CSAT",
        "Show sales revenue and profit by region",
        "Show supply chain shipments and inventory delays",
        "General summary query",
    ]
    from app.database.sql_guard import get_schema_description_for_role

    for role_user in (hr, emp):
        schema = get_schema_description_for_role(role_user.role)
        sys_prompt = f"Generate ONE read-only SQLite SELECT query.\nSchema:\n{schema}"
        for q in prompts:
            sql = fb.generate(sys_prompt, q).content
            res = execute_safe_sql(
                raw_sql=sql,
                role=role_user.role,
                employee_id=role_user.employee_id,
                department_id=role_user.department_id,
                settings=isolated_settings,
            )
            assert res.columns
