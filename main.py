"""Main Streamlit entry point for the Enterprise AI Operations Copilot."""

from __future__ import annotations

import streamlit as st

from app.auth.security import (
    UserContext,
    authenticate_user,
    create_session_token,
    verify_session_token,
)
from app.core.config import (
    Settings,
    get_provider_diagnostics,
    get_settings,
    validate_startup_config,
)
from app.core.exceptions import AuthenticationError
from app.database.etl import seed_database
from app.rag.pipeline import PersistentRAGPipeline
from app.ui.pages_admin import (
    render_audit_logs,
    render_evaluation_monitoring,
    render_user_management,
)
from app.ui.pages_analytics import (
    render_customer_insights,
    render_executive_dashboard,
    render_financial_analytics,
    render_hr_analytics,
    render_operations_analytics,
    render_project_analytics,
    render_report_center,
)
from app.ui.pages_operations import (
    render_ai_assistant,
    render_approval_center,
    render_database_assistant,
    render_knowledge_base,
    render_leave_management,
)
from app.ui.theme import inject_enterprise_theme, render_page_header


@st.cache_resource
def _bootstrap_system() -> Settings:
    settings = get_settings()
    validate_startup_config(settings)
    seed_database(settings)
    rag = PersistentRAGPipeline(settings)
    if rag.count_chunks() == 0:
        rag.ingest_directory()
    return settings


def _render_login(settings: Settings) -> None:
    cfg_status = validate_startup_config(settings)
    diag = get_provider_diagnostics(settings)
    render_page_header(
        "Enterprise AI Operations Copilot",
        "Unified internal intelligence, deterministic analytics, role-filtered RAG, and human-approved workflows.",
        badge=f"LLM: {diag['active_provider']} | {diag['active_model']}",
    )
    for err in cfg_status.errors:
        st.error(err)
    for warn in cfg_status.warnings:
        st.info(warn)

    col_info, col_form = st.columns([1.2, 1])
    with col_info:
        st.subheader("Platform Capabilities")
        st.markdown(
            "- **LangGraph 6-Agent Orchestration:** Supervisor, RAG, Database, Analytics, Workflow, and Verification agents.\n"
            "- **Defense-in-Depth Security:** AST-validated read-only SQL (`sqlglot`), role-filtered ChromaDB retrieval, and `bcrypt` + HMAC sessions.\n"
            "- **Human-in-the-Loop Workflows:** Leave submissions require authorized human manager or HR approval.\n"
            f"- **Active LLM Diagnostics:** `{diag['active_provider']}` / `{diag['active_model']}`."
        )
        with st.expander("Local Development Bootstrap Credentials"):
            st.write(
                "Passwords are never hardcoded in source code. On first DB initialization, "
                "unique passwords are written to `data/storage/logs/bootstrap_credentials.txt` (gitignored) "
                "for `rahul.sharma` (employee), `raj.verma` (manager), `priya.nair` (hr), and `admin.ops` (administrator)."
            )

    with col_form:
        with st.container(border=True):
            st.subheader("Sign In")
            with st.form("login_form"):
                username = st.text_input("Username", placeholder="e.g., admin.ops or rahul.sharma")
                password = st.text_input("Password", type="password")
                if st.form_submit_button("Sign In", type="primary", width="stretch"):
                    try:
                        user_ctx = authenticate_user(username, password, settings)
                        token = create_session_token(user_ctx, settings=settings)
                        st.session_state["session_token"] = token
                        st.rerun()
                    except AuthenticationError as exc:
                        st.error(str(exc))


def _get_authenticated_user(settings: Settings) -> UserContext | None:
    token = st.session_state.get("session_token")
    if not token:
        return None
    try:
        return verify_session_token(token, settings=settings)
    except AuthenticationError:
        st.session_state.pop("session_token", None)
        return None


def main() -> None:
    st.set_page_config(
        page_title="Enterprise AI Operations Copilot",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_enterprise_theme()
    settings = _bootstrap_system()
    user = _get_authenticated_user(settings)

    if user is None:
        _render_login(settings)
        return

    diag = get_provider_diagnostics(settings)
    with st.sidebar:
        st.markdown("### Enterprise Ops Copilot")
        st.markdown(
            f'<div class="eoc-sidebar-card">'
            f'<div style="font-weight:600;font-size:0.95rem;">{user.display_name}</div>'
            f'<div style="font-size:0.78rem;color:#94A3B8;margin-top:2px;">Role: {user.role.upper()}</div>'
            f'<div style="font-size:0.75rem;color:#5EEAD4;margin-top:4px;">LLM: {diag["active_provider"]}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )
        if st.button("Sign Out", width="stretch"):
            st.session_state.pop("session_token", None)
            st.session_state.pop("assistant_history", None)
            st.rerun()
        st.divider()

        nav_items = [
            ("Executive Dashboard", "view_dashboard"),
            ("AI Operations Assistant", "use_assistant"),
            ("Knowledge Base & RAG", "view_knowledge_base"),
            ("Database Assistant", "query_database"),
            ("HR & Workforce Analytics", "view_dashboard"),
            ("Project Analytics", "view_dashboard"),
            ("Financial Analytics", "view_financial_analytics"),
            ("Operations Analytics", "view_ops_analytics"),
            ("Customer Insights", "view_ops_analytics"),
            ("Report Center", "generate_reports"),
            ("Leave Management", "manage_own_leaves"),
            ("Approval Center", "approve_team_leaves"),
            ("User Management", "manage_users"),
            ("Audit Logs", "view_audit_logs"),
            ("Evaluation & Monitoring", "view_evaluation"),
        ]
        allowed_pages = [label for label, perm in nav_items if user.has_permission(perm)]
        choice = st.radio("Workspace", allowed_pages)

    dispatch = {
        "Executive Dashboard": render_executive_dashboard,
        "AI Operations Assistant": render_ai_assistant,
        "Knowledge Base & RAG": render_knowledge_base,
        "Database Assistant": render_database_assistant,
        "HR & Workforce Analytics": render_hr_analytics,
        "Project Analytics": render_project_analytics,
        "Financial Analytics": render_financial_analytics,
        "Operations Analytics": render_operations_analytics,
        "Customer Insights": render_customer_insights,
        "Report Center": render_report_center,
        "Leave Management": render_leave_management,
        "Approval Center": render_approval_center,
        "User Management": render_user_management,
        "Audit Logs": render_audit_logs,
        "Evaluation & Monitoring": render_evaluation_monitoring,
    }
    dispatch[choice](user, settings)


if __name__ == "__main__":
    main()
