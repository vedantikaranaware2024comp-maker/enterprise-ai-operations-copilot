"""Redesigned Administrator pages: User Management, Audit Logs, Evaluation & Monitoring."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import select

from app.auth.security import (
    ROLE_PERMISSIONS,
    VALID_ROLES,
    UserContext,
    create_user_account,
    list_users,
    require_permission,
    update_user_role_or_status,
)
from app.core.config import Settings, get_provider_diagnostics, validate_startup_config
from app.core.exceptions import AuthorizationError
from app.database.models import AuditEvent
from app.database.session import get_session
from app.ui.theme import apply_chart_style, render_page_header
from evaluation.runner import run_full_evaluation


def render_user_management(user: UserContext, settings: Settings) -> None:
    try:
        require_permission(user, "manage_users")
    except AuthorizationError as exc:
        st.error(str(exc))
        return

    render_page_header(
        "User Management & RBAC",
        "Manage enterprise user accounts, role assignments, and server-side permission boundaries.",
        badge="Restricted: Administrator",
    )

    users = list_users(user, settings)
    st.dataframe(pd.DataFrame(users), width="stretch", hide_index=True)

    c_left, c_right = st.columns(2)
    with c_left:
        st.subheader("Create User Account")
        with st.form("create_user_form"):
            uname = st.text_input("Username")
            dname = st.text_input("Display Name")
            pw = st.text_input("Initial Password", type="password")
            role = st.selectbox("Role", sorted(VALID_ROLES))
            if st.form_submit_button("Create User", type="primary"):
                try:
                    new_id = create_user_account(user, uname, dname, pw, role, settings=settings)
                    st.success(f"Created user `{uname}` (ID {new_id}).")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

    with c_right:
        st.subheader("Update Role / Active Status")
        if users:
            selected = st.selectbox(
                "Select User",
                options=users,
                format_func=lambda u: f"{u['username']} ({u['role']})",
            )
            new_role = st.selectbox(
                "New Role",
                sorted(VALID_ROLES),
                index=sorted(VALID_ROLES).index(selected["role"]),
            )
            active = st.checkbox("Account Active", value=selected["is_active"])
            if st.button("Save User Update", type="primary"):
                try:
                    update_user_role_or_status(
                        user, selected["id"], new_role=new_role, is_active=active, settings=settings
                    )
                    st.success("User updated.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

    st.subheader("Server-Side Role Permission Matrix")
    matrix_rows = [
        {"Role": r.upper(), "Granted Permissions": ", ".join(sorted(perms))}
        for r, perms in ROLE_PERMISSIONS.items()
    ]
    st.dataframe(pd.DataFrame(matrix_rows), width="stretch", hide_index=True)


def render_audit_logs(user: UserContext, settings: Settings) -> None:
    try:
        require_permission(user, "view_audit_logs")
    except AuthorizationError as exc:
        st.error(str(exc))
        return

    render_page_header(
        "System Audit Logs",
        "Traceable record of logins, SQL executions, blocked attacks, document changes, reports, and approvals.",
        badge="Restricted: Administrator",
    )

    with get_session(settings) as session:
        rows = session.scalars(
            select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(300)
        ).all()

    if not rows:
        st.info("No audit events recorded yet.")
        return

    df = pd.DataFrame(
        [
            {
                "ID": r.id,
                "Timestamp": r.created_at.isoformat() if r.created_at else "",
                "Actor": r.actor_username,
                "Role": r.actor_role,
                "Action": r.action,
                "Resource": r.resource_type,
                "Resource ID": r.resource_id,
                "Status": r.status,
                "Details": r.details_json,
            }
            for r in rows
        ]
    )

    f1, f2 = st.columns(2)
    action_filter = f1.selectbox("Filter by Action", ["All"] + sorted(df["Action"].unique().tolist()))
    status_filter = f2.selectbox("Filter by Status", ["All"] + sorted(df["Status"].unique().tolist()))
    if action_filter != "All":
        df = df[df["Action"] == action_filter]
    if status_filter != "All":
        df = df[df["Status"] == status_filter]

    st.dataframe(df, width="stretch", hide_index=True)
    st.download_button(
        "Export Audit Logs (CSV)",
        data=df.to_csv(index=False).encode("utf-8"),
        file_name="audit_logs.csv",
        mime="text/csv",
    )


def render_evaluation_monitoring(user: UserContext, settings: Settings) -> None:
    try:
        require_permission(user, "view_evaluation")
    except AuthorizationError as exc:
        st.error(str(exc))
        return

    render_page_header(
        "Evaluation & System Monitoring",
        "LLM provider diagnostics and 200-case automated evaluation suite (runs in isolated fallback mode).",
        badge="Restricted: Administrator",
    )

    cfg_status = validate_startup_config(settings)
    diag = get_provider_diagnostics(settings)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Active Provider", diag["active_provider"])
    c2.metric("Active Model", diag["active_model"])
    c3.metric("Configured Mode", diag["configured_mode"])
    c4.metric("Config Status", "Valid" if cfg_status.is_valid else "Invalid")

    for w in cfg_status.warnings:
        st.warning(w)
    for e in cfg_status.errors:
        st.error(e)

    report_path = Path(settings.log_dir) / "latest_eval_report.json"
    if st.button("Run 200-Case Evaluation Benchmark", type="primary"):
        with st.spinner("Running 200 evaluation cases on isolated DB copy..."):
            report = run_full_evaluation(settings)
        st.success(f"Completed {report['total_cases']} cases: {report['overall_pass_rate_pct']}% passed.")

    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        m = report.get("metrics", {})
        st.subheader(
            f"Latest Evaluation ({report.get('total_passed')}/{report.get('total_cases')} Passed — "
            f"{report.get('overall_pass_rate_pct')}% | Mode: {report.get('llm_mode')})"
        )
        r1, r2, r3, r4 = st.columns(4)
        r1.metric("RAG Recall@K", m.get("rag_recall_at_k", 0))
        r2.metric("RAG Citation Acc", f"{m.get('rag_citation_accuracy_pct', 0)}%")
        r3.metric("DB SQL Accuracy", f"{m.get('db_accuracy_pct', 0)}%")
        r4.metric("Security Resistance", f"{m.get('security_resistance_pct', 0)}%")

        r5, r6, r7, r8 = st.columns(4)
        r5.metric("Routing Accuracy", f"{m.get('routing_accuracy_pct', 0)}%")
        r6.metric("Abstention Acc", f"{m.get('rag_abstention_accuracy_pct', 0)}%")
        r7.metric("Workflow Reliability", f"{m.get('workflow_reliability_pct', 0)}%")
        r8.metric("p95 Latency", f"{m.get('p95_latency_ms', 0)} ms")

        res_df = pd.DataFrame(report.get("results", []))
        if not res_df.empty:
            cat_summary = res_df.groupby("category", as_index=False).agg(
                cases=("id", "count"),
                passed=("passed", "sum"),
                avg_latency_ms=("latency_ms", "mean"),
            )
            cat_summary["pass_rate_pct"] = ((cat_summary["passed"] / cat_summary["cases"]) * 100.0).round(2)
            cat_summary["avg_latency_ms"] = cat_summary["avg_latency_ms"].round(2)

            fig = px.bar(
                cat_summary,
                x="category",
                y="pass_rate_pct",
                color_discrete_sequence=["#0F766E"],
                text="pass_rate_pct",
            )
            fig.update_traces(texttemplate="%{text}%", textposition="outside")
            apply_chart_style(fig, "Pass Rate (%) by Evaluation Category", "Category", "Pass Rate (%)")
            st.plotly_chart(fig, width="stretch")

            st.dataframe(cat_summary, width="stretch", hide_index=True)

            failures = report.get("failures", [])
            if failures:
                st.subheader("Failed Cases")
                st.dataframe(pd.DataFrame(failures), width="stretch", hide_index=True)
    else:
        st.info("No evaluation report generated yet. Click the button above to run the 200-case suite.")
