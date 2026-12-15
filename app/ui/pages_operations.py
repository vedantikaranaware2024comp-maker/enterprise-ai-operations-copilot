"""Interactive AI Assistant, Knowledge Base, Database Assistant, Leave & Approval pages."""

from __future__ import annotations

import tempfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

from app.agents.copilot_graph import CopilotOrchestrator
from app.auth.security import UserContext, record_audit_event, require_permission
from app.core.config import Settings, get_provider_diagnostics
from app.core.exceptions import AuthorizationError, CopilotError, LLMProviderError, SQLValidationError, WorkflowError
from app.database.sql_guard import execute_safe_sql, get_schema_description_for_role
from app.rag.pipeline import PersistentRAGPipeline
from app.services.llm import get_llm_client
from app.workflows.leave_workflow import (
    cancel_leave_request,
    decide_leave_request,
    list_leave_balances_for_user,
    list_leave_requests_for_user,
    submit_leave_request,
)


def render_ai_assistant(user: UserContext, settings: Settings) -> None:
    require_permission(user, "use_assistant")
    st.header("AI Operations Assistant (LangGraph Multi-Agent)")
    diag = get_provider_diagnostics(settings)
    try:
        llm = get_llm_client(settings)
    except LLMProviderError as exc:
        st.error(f"LLM configuration error ({diag['configured_mode']} mode): {exc}")
        return

    if llm.is_fallback:
        st.warning(
            f"Running in **Disclosed Fallback Mode** (`{llm.provider_name}` / `{llm.model_name}`): "
            f"{llm.fallback_reason or 'No live GROQ_API_KEY configured.'}"
        )
    else:
        st.success(f"Connected to live LLM provider: `{llm.provider_name}` (model: `{llm.model_name}`)")

    with st.expander("Example Enterprise Queries"):
        st.markdown(
            "- *What is our company's leave policy?*\n"
            "- *How many projects are currently In Progress?*\n"
            "- *Analyze HR attrition rate and overtime impact across departments.*\n"
            "- *Show my remaining leave balances.*\n"
            "- *Create a leave request for 2026-12-26 to 2026-12-27.*"
        )

    if "assistant_history" not in st.session_state:
        st.session_state["assistant_history"] = []

    for msg in st.session_state["assistant_history"]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg.get("meta"):
                st.caption(msg["meta"])

    prompt = st.chat_input("Ask the Enterprise AI Operations Copilot...")
    if prompt:
        st.session_state["assistant_history"].append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.spinner("Supervisor coordinating specialist & verification agents..."):
            rag = PersistentRAGPipeline(settings)
            orchestrator = CopilotOrchestrator(settings=settings, llm_client=llm, rag_pipeline=rag)
            res = orchestrator.run(prompt, user)

        answer = res.get("final_answer", "No response generated.")
        fallback_notice = res.get("fallback_notice")
        meta = (
            f"Provider: `{res.get('provider_used', llm.provider_name)}` (`{res.get('model_used', llm.model_name)}`) | "
            f"Intent: `{res.get('intent')}` | Verified: `{res.get('verification_passed')}` "
            f"| Notes: {res.get('verification_notes', '')} | Latency: `{res.get('latency_ms', 0)} ms`"
        )
        with st.chat_message("assistant"):
            if fallback_notice:
                st.warning(fallback_notice)
            if res.get("error") and res.get("intent") == "provider_error":
                st.error(answer)
            else:
                st.markdown(answer)
            st.caption(meta)

        st.session_state["assistant_history"].append(
            {"role": "assistant", "content": answer, "meta": meta}
        )


def render_knowledge_base(user: UserContext, settings: Settings) -> None:
    require_permission(user, "view_knowledge_base")
    st.header("Enterprise Knowledge Base & Persistent RAG")
    rag = PersistentRAGPipeline(settings)
    try:
        llm = get_llm_client(settings)
    except LLMProviderError as exc:
        st.error(f"LLM initialization error: {exc}")
        return

    st.caption(
        f"Persistent ChromaDB chunks indexed: **{rag.count_chunks()}** | "
        f"Role filter: `{user.role}` | Provider: `{llm.provider_name}` (`{llm.model_name}`)."
    )

    query = st.text_input("Search company policies, handbooks, and SOPs")
    if st.button("Search Knowledge Base", type="primary") and query.strip():
        with st.spinner("Retrieving authorized passages..."):
            try:
                ans = rag.answer_question(query=query, user_role=user.role, llm_client=llm)
            except LLMProviderError as exc:
                st.error(f"LLM generation failed: {exc}")
                ans = None
        if ans is not None:
            if ans.is_fallback:
                st.info("Answer generated using disclosed Local Fallback summarizer.")
            if ans.abstained:
                st.warning(ans.answer)
            else:
                st.markdown(ans.answer)
                st.subheader("Source Citations & Evidence")
                for ch in ans.retrieved_chunks:
                    with st.expander(f"{ch.filename} — Section/Page {ch.page_number} (distance: {ch.distance})"):
                        st.write(ch.text)

    st.divider()
    st.subheader("Indexed Document Registry")
    docs = rag.list_documents()
    if docs:
        doc_rows = [
            {
                "Doc ID": d.doc_id,
                "Filename": d.filename,
                "Department": d.department,
                "Allowed Roles": d.allowed_roles,
                "Chunks": d.chunk_count,
                "SHA-256 (prefix)": d.content_hash[:12],
                "Status": d.status,
            }
            for d in docs
        ]
        st.dataframe(pd.DataFrame(doc_rows), use_container_width=True, hide_index=True)

    if user.has_permission("manage_documents"):
        st.subheader("Upload & Index New Document (HR / Admin)")
        uploaded = st.file_uploader("Upload PDF, Markdown (.md), or TXT", type=["pdf", "md", "txt"])
        col1, col2 = st.columns(2)
        with col1:
            dept = st.text_input("Department Tag", value="Human Resources")
        with col2:
            roles = st.multiselect(
                "Allowed Roles",
                ["employee", "manager", "hr", "administrator"],
                default=["employee", "manager", "hr", "administrator"],
            )
        if uploaded is not None and st.button("Ingest Uploaded Document"):
            suffix = Path(uploaded.name).suffix.lower()
            if suffix not in {".pdf", ".md", ".txt"}:
                st.error("Unsupported file format.")
            else:
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tf:
                    tf.write(uploaded.getbuffer())
                    tmp_path = Path(tf.name)
                try:
                    # Rename temp path stem conceptually via doc_id or copy to data/documents
                    dest = Path("data/documents") / Path(uploaded.name).name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(tmp_path.read_bytes())
                    res = rag.ingest_file(dest, department=dept, allowed_roles=roles)
                    record_audit_event(
                        action="document_ingested",
                        resource_type="document",
                        resource_id=res["doc_id"],
                        status=res["status"],
                        user=user,
                        settings=settings,
                    )
                    st.success(f"Document processed: {res}")
                except CopilotError as exc:
                    st.error(f"Ingestion failed: {exc}")
                finally:
                    tmp_path.unlink(missing_ok=True)


def render_database_assistant(user: UserContext, settings: Settings) -> None:
    require_permission(user, "query_database")
    st.header("Secure Database Assistant (Read-Only AST-Validated SQL)")
    st.caption(
        "All queries are parsed via sqlglot AST validation, restricted to allowlisted tables/columns, "
        f"scoped to role `{user.role}`, capped at `{settings.sql_max_rows}` rows, and executed on a read-only connection."
    )

    with st.expander("Authorized Schema for Your Role"):
        st.code(get_schema_description_for_role(user.role), language="text")

    mode = st.radio("Query Mode", ["Natural Language -> SQL", "Direct Read-Only SQL"], horizontal=True)
    if mode == "Natural Language -> SQL":
        nl_q = st.text_input("Ask a data question (e.g., 'Count projects by overall health')")
        if st.button("Generate & Run Safe SQL", type="primary") and nl_q.strip():
            try:
                llm = get_llm_client(settings)
                schema_txt = get_schema_description_for_role(user.role)
                sys_prompt = (
                    "Generate ONE read-only SQLite SELECT query using exact table/column names. "
                    "Return ONLY raw SQL.\n"
                    f"Schema for role '{user.role}':\n{schema_txt}"
                )
                resp = llm.generate(sys_prompt, nl_q)
                st.session_state["last_sql_input"] = resp.content
                if resp.is_fallback:
                    st.info("SQL generated in disclosed Local Fallback Mode.")
            except LLMProviderError as exc:
                st.error(f"SQL generation failed: {exc}")
                return
    else:
        default_sql = "SELECT status, COUNT(*) AS project_count FROM projects GROUP BY status"
        st.session_state["last_sql_input"] = st.text_area(
            "Enter Read-Only SELECT Query",
            value=st.session_state.get("last_sql_input", default_sql),
            height=110,
        )
        run_direct = st.button("Execute Safe SQL", type="primary")
        if not run_direct:
            return

    sql_candidate = st.session_state.get("last_sql_input")
    if sql_candidate:
        try:
            res = execute_safe_sql(
                raw_sql=sql_candidate,
                role=user.role,
                employee_id=user.employee_id,
                department_id=user.department_id,
                settings=settings,
            )
            record_audit_event(
                action="sql_query_executed",
                resource_type="database",
                resource_id=",".join(res.tables_accessed),
                status="success",
                user=user,
                details={"row_count": res.row_count, "execution_ms": res.execution_ms},
                settings=settings,
            )
            st.code(res.validated_sql, language="sql")
            st.caption(f"Returned {res.row_count} row(s) in {res.execution_ms} ms from {res.tables_accessed}")
            if res.rows:
                df = pd.DataFrame(res.rows)
                st.dataframe(df, use_container_width=True, hide_index=True)
                st.download_button(
                    "Export Query Results (CSV)",
                    data=df.to_csv(index=False).encode("utf-8"),
                    file_name="query_results.csv",
                    mime="text/csv",
                )
            else:
                st.info("Query succeeded and returned 0 rows.")
        except (AuthorizationError, SQLValidationError) as exc:
            record_audit_event(
                action="sql_query_blocked",
                resource_type="database",
                resource_id="sql_guard",
                status="blocked",
                user=user,
                details={"error": str(exc)},
                settings=settings,
            )
            st.error(f"Query blocked by SQL Security Guard: {exc}")


def render_leave_management(user: UserContext, settings: Settings) -> None:
    require_permission(user, "manage_own_leaves")
    st.header("Leave & Workflow Management")
    st.caption("Submissions are validated deterministically, checked for duplicates/balances, and routed to human manager approval.")

    balances = list_leave_balances_for_user(user, settings)
    if balances:
        cols = st.columns(len(balances))
        for col, bal in zip(cols, balances):
            col.metric(
                f"{bal['leave_type']} Leave ({bal['year']})",
                f"{bal['remaining_days']} days left",
                f"Used {bal['used_days']} / {bal['allocated_days']}",
            )

    st.subheader("Submit New Leave Request")
    with st.form("submit_leave_form"):
        c1, c2, c3 = st.columns(3)
        with c1:
            ltype = st.selectbox("Leave Type", ["Casual", "Sick", "Earned"])
        with c2:
            s_date = st.date_input("Start Date", value=date.today() + timedelta(days=7))
        with c3:
            e_date = st.date_input("End Date", value=date.today() + timedelta(days=8))
        reason = st.text_input("Reason", placeholder="Brief reason for leave")
        submitted = st.form_submit_button("Submit Leave Request", type="primary")
        if submitted:
            try:
                res = submit_leave_request(user, ltype, s_date, e_date, reason, settings)
                st.success(
                    f"Leave request `{res['request_code']}` created ({res['days']} day(s)) and paused for human approval."
                )
            except (WorkflowError, AuthorizationError) as exc:
                st.error(str(exc))

    st.subheader("My Leave Requests")
    reqs = list_leave_requests_for_user(user, settings=settings)
    if not reqs:
        st.info("No leave requests found.")
    else:
        st.dataframe(pd.DataFrame(reqs), use_container_width=True, hide_index=True)
        pending_own = [
            r for r in reqs
            if r["status"] == "pending_approval" and r["employee_id"] == user.employee_id
        ]
        if pending_own:
            cancel_choice = st.selectbox(
                "Cancel Pending Request",
                options=pending_own,
                format_func=lambda r: f"{r['request_code']} ({r['leave_type']} {r['start_date']}..{r['end_date']})",
            )
            if st.button("Cancel Selected Request"):
                try:
                    c_res = cancel_leave_request(user, cancel_choice["id"], settings)
                    st.success(f"Cancelled `{c_res['request_code']}`.")
                    st.rerun()
                except (WorkflowError, AuthorizationError) as exc:
                    st.error(str(exc))


def render_approval_center(user: UserContext, settings: Settings) -> None:
    try:
        require_permission(user, "approve_team_leaves")
    except AuthorizationError as exc:
        st.error(str(exc))
        return

    st.header("Human Approval Center")
    st.caption(
        "LangGraph human-in-the-loop gate: only authorized Managers, HR, or Administrators may approve or reject requests. "
        "Self-approval is blocked server-side."
    )

    pending = list_leave_requests_for_user(
        user, pending_only=True, for_approval_center=True, settings=settings
    )
    if not pending:
        st.info("There are no pending leave requests awaiting your approval.")
        return

    for req in pending:
        with st.container(border=True):
            c1, c2 = st.columns([3, 2])
            with c1:
                st.markdown(
                    f"**{req['request_code']}** — {req['employee_name']} | "
                    f"`{req['leave_type']}` ({req['start_date']} to {req['end_date']}, **{req['days']} day(s)**)"
                )
                st.write(f"Reason: {req['reason']}")
            with c2:
                comment = st.text_input("Decision Comment", key=f"cmt_{req['id']}")
                b1, b2 = st.columns(2)
                if b1.button("Approve", key=f"app_{req['id']}", type="primary"):
                    try:
                        decide_leave_request(user, req["id"], "approved", comment, settings)
                        st.success(f"Approved {req['request_code']}.")
                        st.rerun()
                    except (WorkflowError, AuthorizationError) as exc:
                        st.error(str(exc))
                if b2.button("Reject", key=f"rej_{req['id']}"):
                    try:
                        decide_leave_request(user, req["id"], "rejected", comment, settings)
                        st.warning(f"Rejected {req['request_code']}.")
                        st.rerun()
                    except (WorkflowError, AuthorizationError) as exc:
                        st.error(str(exc))
