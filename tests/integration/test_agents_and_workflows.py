"""Integration tests for LangGraph 6-agent orchestration, human-approved workflows, and Streamlit UI."""

from __future__ import annotations

from datetime import date

import pytest

from app.agents.copilot_graph import CopilotOrchestrator
from app.core.exceptions import AuthorizationError, WorkflowError
from app.workflows.leave_workflow import (
    cancel_leave_request,
    decide_leave_request,
    list_leave_balances_for_user,
    submit_leave_request,
)


def test_langgraph_multi_agent_routing_and_verification(isolated_settings, seeded_rag, user_contexts, mock_llm) -> None:
    hr = user_contexts["hr"]
    orch = CopilotOrchestrator(settings=isolated_settings, llm_client=mock_llm, rag_pipeline=seeded_rag)

    rag_res = orch.run("What is our company's leave policy?", hr)
    assert rag_res["intent"] == "rag"
    assert rag_res["verification_passed"] is True
    assert rag_res["citations"]

    db_res = orch.run("How many projects are in the database?", hr)
    assert db_res["intent"] == "database"
    assert db_res["verification_passed"] is True
    assert db_res.get("sql_used") is not None

    an_res = orch.run("Analyze HR attrition rate across departments", hr)
    assert an_res["intent"] == "analytics"
    assert an_res["verification_passed"] is True

    amb_res = orch.run("Hello", hr)
    assert amb_res["intent"] == "ambiguous"
    assert amb_res["llm_calls"] == 1


def test_verification_agent_marks_failures_false(isolated_settings, seeded_rag, user_contexts) -> None:
    from app.services.llm import MockLLMClient

    emp = user_contexts["employee"]
    hr = user_contexts["hr"]

    # 1. Database authorization failure -> verification_passed MUST be False
    def _bad_sql_responder(sys_p: str, _u: str) -> str:
        if "classify the user request" in sys_p.lower():
            return '{"intent": "database", "sub_tasks": ["database"], "reason": "test"}'
        return "SELECT monthly_income FROM employees"

    orch_db = CopilotOrchestrator(
        settings=isolated_settings,
        llm_client=MockLLMClient(_bad_sql_responder),
        rag_pipeline=seeded_rag,
    )
    db_fail = orch_db.run("Show employee monthly income", emp)
    assert db_fail["verification_passed"] is False
    assert "failed" in db_fail["verification_notes"].lower()

    # 2. Analytics authorization failure (employee requesting financial analytics) -> False
    def _an_responder(sys_p: str, _u: str) -> str:
        return '{"intent": "analytics", "sub_tasks": ["analytics"], "reason": "test"}'

    orch_an = CopilotOrchestrator(
        settings=isolated_settings,
        llm_client=MockLLMClient(_an_responder),
        rag_pipeline=seeded_rag,
    )
    an_fail = orch_an.run("Show financial revenue analytics", emp)
    assert an_fail["verification_passed"] is False
    assert "failed" in an_fail["verification_notes"].lower()

    # 3. RAG invented citation -> verification_passed MUST be False
    def _fake_cite_responder(sys_p: str, _u: str) -> str:
        if "classify the user request" in sys_p.lower():
            return '{"intent": "rag", "sub_tasks": ["rag"], "reason": "test"}'
        return "Employees get 99 days of leave [invented_secret_policy.pdf, p.1]."

    orch_rag = CopilotOrchestrator(
        settings=isolated_settings,
        llm_client=MockLLMClient(_fake_cite_responder),
        rag_pipeline=seeded_rag,
    )
    rag_fail = orch_rag.run("How many days of Casual Leave do employees get?", hr)
    assert rag_fail["verification_passed"] is False
    assert "citation verification failed" in rag_fail["verification_notes"].lower()


def test_human_approved_leave_workflow_lifecycle(isolated_settings, user_contexts) -> None:
    emp = user_contexts["employee"]
    mgr = user_contexts["manager"]

    before_casual = next(
        b["remaining_days"]
        for b in list_leave_balances_for_user(emp, isolated_settings)
        if b["leave_type"] == "Casual"
    )

    # Submit valid request -> paused at pending_approval
    sub = submit_leave_request(
        emp, "Casual", date(2027, 4, 10), date(2027, 4, 11), "Family travel", isolated_settings
    )
    assert sub["status"] == "pending_approval"
    lr_id = sub["leave_request_id"]

    # Duplicate submission must fail
    with pytest.raises(WorkflowError):
        submit_leave_request(
            emp, "Casual", date(2027, 4, 10), date(2027, 4, 11), "Duplicate", isolated_settings
        )

    # Self-approval must fail
    with pytest.raises(AuthorizationError):
        decide_leave_request(emp, lr_id, "approved", "Self approve", isolated_settings)

    # Authorized manager approves -> status approved & balance deducted
    dec = decide_leave_request(mgr, lr_id, "approved", "Approved", isolated_settings)
    assert dec["status"] == "approved"

    after_casual = next(
        b["remaining_days"]
        for b in list_leave_balances_for_user(emp, isolated_settings)
        if b["leave_type"] == "Casual"
    )
    assert after_casual == before_casual - 2


def test_leave_cancellation_and_validation(isolated_settings, user_contexts) -> None:
    emp = user_contexts["employee"]
    sub = submit_leave_request(
        emp, "Sick", date(2027, 5, 3), date(2027, 5, 3), "Medical visit", isolated_settings
    )
    cancelled = cancel_leave_request(emp, sub["leave_request_id"], isolated_settings)
    assert cancelled["status"] == "cancelled"

    with pytest.raises(WorkflowError):
        submit_leave_request(
            emp, "Casual", date(2027, 5, 10), date(2027, 5, 8), "Bad range", isolated_settings
        )


def test_streamlit_app_renders_login_screen(isolated_settings) -> None:
    from streamlit.testing.v1 import AppTest
    from app.core.config import BASE_DIR
    from app.ui.theme import ENTERPRISE_CSS

    at = AppTest.from_file(str(BASE_DIR / "main.py"), default_timeout=20)
    at.run()
    assert not at.exception
    assert any("Enterprise AI Operations Copilot" in h.value for h in at.header)
    assert any(ENTERPRISE_CSS.strip()[:60] in m.value for m in at.markdown)
    assert any("eoc-header" in m.value for m in at.markdown)


def test_streamlit_authenticated_pages_and_assistant(
    isolated_settings, seeded_rag, user_contexts, monkeypatch: pytest.MonkeyPatch
) -> None:
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from app.auth.security import create_session_token
    from app.core.config import BASE_DIR

    monkeypatch.setenv("LLM_PROVIDER", "fallback")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("DATABASE_URL", isolated_settings.database_url)
    monkeypatch.setenv("CHROMA_PERSIST_DIR", isolated_settings.chroma_persist_dir)
    monkeypatch.setenv("CHROMA_COLLECTION_NAME", isolated_settings.chroma_collection_name)
    monkeypatch.setenv("LOG_DIR", isolated_settings.log_dir)
    monkeypatch.setenv("SESSION_SECRET", isolated_settings.session_secret)
    st.cache_resource.clear()

    hr = user_contexts["hr"]
    token = create_session_token(hr, settings=isolated_settings)

    at = AppTest.from_file(str(BASE_DIR / "main.py"), default_timeout=25)
    at.session_state["session_token"] = token
    at.run()
    assert not at.exception
    assert any("Executive Operations Dashboard" in h.value for h in at.header)

    # Navigate to AI Operations Assistant and run a representative query
    at.sidebar.radio[0].set_value("AI Operations Assistant").run()
    assert not at.exception
    assert any("AI Operations Assistant" in h.value for h in at.header)
    at.chat_input[0].set_value("How many projects are currently In Progress?").run()
    assert not at.exception
    assert any("Database Query Result" in m.value for m in at.markdown)

    # Navigate to Knowledge Base & RAG
    at.sidebar.radio[0].set_value("Knowledge Base & RAG").run()
    assert not at.exception
    at.text_input[0].set_value("Casual Leave").run()
    next(b for b in at.button if "Search Knowledge Base" in b.label).click().run()
    assert not at.exception
    assert any("Source Citations" in s.value for s in at.subheader)

    # Navigate to Database Assistant
    at.sidebar.radio[0].set_value("Database Assistant").run()
    assert not at.exception
    at.text_input[0].set_value("Show project counts").run()
    next(b for b in at.button if "Generate & Run Safe SQL" in b.label).click().run()
    assert not at.exception
    assert any("projects" in c.value for c in at.code)


def test_streamlit_all_admin_and_analytics_pages_render(
    isolated_settings, seeded_rag, user_contexts, monkeypatch: pytest.MonkeyPatch
) -> None:
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from app.auth.security import create_session_token
    from app.core.config import BASE_DIR

    monkeypatch.setenv("LLM_PROVIDER", "fallback")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("DATABASE_URL", isolated_settings.database_url)
    monkeypatch.setenv("CHROMA_PERSIST_DIR", isolated_settings.chroma_persist_dir)
    monkeypatch.setenv("CHROMA_COLLECTION_NAME", isolated_settings.chroma_collection_name)
    monkeypatch.setenv("LOG_DIR", isolated_settings.log_dir)
    monkeypatch.setenv("SESSION_SECRET", isolated_settings.session_secret)
    st.cache_resource.clear()

    from app.ui.theme import ENTERPRISE_CSS

    admin = user_contexts["administrator"]
    token = create_session_token(admin, settings=isolated_settings)
    at = AppTest.from_file(str(BASE_DIR / "main.py"), default_timeout=25)
    at.session_state["session_token"] = token
    at.run()
    assert not at.exception
    assert any(ENTERPRISE_CSS.strip()[:60] in m.value for m in at.markdown)

    for page_name in [
        "HR & Workforce Analytics",
        "Project Analytics",
        "Financial Analytics",
        "Operations Analytics",
        "Customer Insights",
        "Report Center",
        "Leave Management",
        "Approval Center",
        "User Management",
        "Audit Logs",
        "Evaluation & Monitoring",
    ]:
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception, f"Exception on page {page_name}: {at.exception}"
        assert any(ENTERPRISE_CSS.strip()[:60] in m.value for m in at.markdown), f"Theme CSS missing on {page_name}"
        assert any("eoc-header" in m.value for m in at.markdown), f"Enterprise header missing on {page_name}"


def test_chatbot_leave_submission_requires_complete_details(isolated_settings, seeded_rag, user_contexts, mock_llm) -> None:
    from app.workflows.leave_workflow import list_leave_requests_for_user

    emp = user_contexts["employee"]
    orch = CopilotOrchestrator(settings=isolated_settings, llm_client=mock_llm, rag_pipeline=seeded_rag)
    before_count = len(list_leave_requests_for_user(emp, settings=isolated_settings))

    # 1. Incomplete request with no dates/type/reason -> must ask for clarification, NOT invent default dates
    res_missing = orch.run("Create a leave request for me", emp)
    assert res_missing["intent"] == "workflow"
    assert res_missing["verification_passed"] is True
    assert res_missing["agent_outputs"]["workflow"]["status"] == "needs_clarification"
    assert len(list_leave_requests_for_user(emp, settings=isolated_settings)) == before_count

    # 2. Has type and dates, missing reason -> must still ask instead of creating partial DB record
    res_no_reason = orch.run("Submit Casual leave from 2027-07-10 to 2027-07-11", emp)
    assert res_no_reason["agent_outputs"]["workflow"]["status"] == "needs_clarification"
    assert len(list_leave_requests_for_user(emp, settings=isolated_settings)) == before_count

    # 3. Complete details -> submits cleanly as pending_approval
    res_complete = orch.run(
        "Submit Casual leave from 2027-07-10 to 2027-07-11 for family trip",
        emp,
    )
    assert res_complete["verification_passed"] is True
    assert res_complete["agent_outputs"]["workflow"]["status"] == "pending_approval"
    assert len(list_leave_requests_for_user(emp, settings=isolated_settings)) == before_count + 1
