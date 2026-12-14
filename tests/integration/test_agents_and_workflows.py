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

    at = AppTest.from_file(str(BASE_DIR / "main.py"), default_timeout=20)
    at.run()
    assert not at.exception
    assert any("Enterprise AI Operations Copilot" in t.value for t in at.title)
