"""Redesigned AI Assistant, Knowledge Base, Database Assistant, Leave & Approval pages."""

from __future__ import annotations

import re
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

from app.agents.copilot_graph import CopilotOrchestrator
from app.auth.security import UserContext, record_audit_event, require_permission
from app.core.config import BASE_DIR, Settings, get_provider_diagnostics
from app.core.exceptions import (
    AuthorizationError,
    CopilotError,
    LLMProviderError,
    SQLValidationError,
    WorkflowError,
)
from app.database.sql_guard import execute_safe_sql, get_schema_description_for_role
from app.rag.pipeline import PersistentRAGPipeline
from app.services.llm import get_llm_client
from app.ui.theme import render_page_header
from app.workflows.leave_workflow import (
    cancel_leave_request,
    decide_leave_request,
    list_leave_balances_for_user,
    list_leave_requests_for_user,
    submit_leave_request,
)


def render_ai_assistant(user: UserContext, settings: Settings) -> None:
    require_permission(user, "use_assistant")
    diag = get_provider_diagnostics(settings)

    try:
        llm = get_llm_client(settings)
    except LLMProviderError as exc:
        render_page_header("AI Operations Assistant", "LangGraph multi-agent enterprise assistant.")
        st.error(f"LLM configuration error ({diag['configured_mode']} mode): {exc}")
        return

    mode_badge = (
        f"Provider: {llm.provider_name} | Model: {llm.model_name}"
        if not llm.is_fallback
        else f"Fallback Mode ({llm.model_name})"
    )
    render_page_header(
        "AI Operations Assistant",
        "Routes requests across RAG, read-only SQL, deterministic analytics, workflows, and verification.",
        badge=mode_badge,
    )

    if llm.is_fallback:
        st.warning(
            f"**Disclosed Fallback Mode Active:** {llm.fallback_reason or 'No live GROQ_API_KEY configured.'}"
        )

    if "assistant_history" not in st.session_state:
        st.session_state["assistant_history"] = []

    c_clear, _ = st.columns([1, 4])
    if c_clear.button("Clear Conversation"):
        st.session_state["assistant_history"] = []
        st.rerun()

    # Compact prompt suggestion chips
    st.caption("Quick prompts:")
    q_cols = st.columns(4)
    sample_prompts = [
        "What is our company's leave policy?",
        "How many projects are currently In Progress?",
        "Analyze HR attrition rate across departments",
        "Show my remaining leave balances",
    ]
    selected_chip = None
    for idx, (col, sp) in enumerate(zip(q_cols, sample_prompts)):
        if col.button(sp, key=f"chip_{idx}"):
            selected_chip = sp

    for msg in st.session_state["assistant_history"]:
        with st.chat_message(msg["role"]):
            if msg.get("fallback_notice"):
                st.warning(msg["fallback_notice"])
            if msg.get("is_error"):
                st.error(msg["content"])
            else:
                st.markdown(msg["content"])
            if msg.get("sql_rows"):
                st.dataframe(pd.DataFrame(msg["sql_rows"]), width="stretch", hide_index=True)
            if msg.get("citations") or msg.get("sql_used") or msg.get("meta"):
                with st.expander("Execution Trace & Sources"):
                    if msg.get("meta"):
                        st.caption(msg["meta"])
                    if msg.get("sql_used"):
                        st.code(msg["sql_used"], language="sql")
                    if msg.get("citations"):
                        for cite in msg["citations"]:
                            st.write(f"- `{cite['filename']}` (Section/Page {cite['page_number']}, dept: {cite['department']})")

    chat_val = st.chat_input("Ask about policies, projects, analytics, or leave requests...")
    prompt = selected_chip or chat_val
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
        is_error = bool(res.get("error") and not res.get("verification_passed"))
        meta = (
            f"Provider: `{res.get('provider_used', llm.provider_name)}` (`{res.get('model_used', llm.model_name)}`) | "
            f"Intent: `{res.get('intent')}` | Verified: `{res.get('verification_passed')}` | "
            f"Notes: {res.get('verification_notes', '')} | Latency: `{res.get('latency_ms', 0)} ms`"
        )
        sql_rows = res.get("sql_rows") or []
        sql_used = res.get("sql_used")
        citations = res.get("citations") or []

        with st.chat_message("assistant"):
            if fallback_notice:
                st.warning(fallback_notice)
            if is_error:
                st.error(answer)
            else:
                st.markdown(answer)
            if sql_rows:
                st.dataframe(pd.DataFrame(sql_rows), width="stretch", hide_index=True)
            with st.expander("Execution Trace & Sources"):
                st.caption(meta)
                if sql_used:
                    st.code(sql_used, language="sql")
                if citations:
                    for cite in citations:
                        st.write(f"- `{cite['filename']}` (Section/Page {cite['page_number']}, dept: {cite['department']})")

        st.session_state["assistant_history"].append(
            {
                "role": "assistant",
                "content": answer,
                "meta": meta,
                "fallback_notice": fallback_notice,
                "is_error": is_error,
                "sql_rows": sql_rows,
                "sql_used": sql_used,
                "citations": citations,
            }
        )


def render_knowledge_base(user: UserContext, settings: Settings) -> None:
    require_permission(user, "view_knowledge_base")
    rag = PersistentRAGPipeline(settings)
    try:
        llm = get_llm_client(settings)
    except LLMProviderError as exc:
        render_page_header("Enterprise Knowledge Base & RAG", "Persistent role-filtered document search.")
        st.error(f"LLM initialization error: {exc}")
        return

    render_page_header(
        "Enterprise Knowledge Base & RAG",
        "Persistent ChromaDB retrieval with SHA-256 versioning, role-based filtering, and source citations.",
        badge=f"Indexed Chunks: {rag.count_chunks()} | Role Filter: {user.role.upper()}",
    )

    query = st.text_input("Search company policies, handbooks, and SOPs", placeholder="e.g., What is the advance notice rule for planned leave?")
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
                    with st.expander(f"{ch.filename} — Section/Page {ch.page_number} (cosine distance: {ch.distance})"):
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
                "SHA-256": d.content_hash[:12],
                "Status": d.status,
            }
            for d in docs
        ]
        st.dataframe(pd.DataFrame(doc_rows), width="stretch", hide_index=True)
    else:
        st.info("No documents are currently indexed.")

    if user.has_permission("manage_documents"):
        col_up, col_del = st.columns(2)
        with col_up:
            st.subheader("Upload & Index Document")
            uploaded = st.file_uploader("Upload PDF, Markdown (.md), or TXT", type=["pdf", "md", "txt"])
            dept = st.text_input("Department Tag", value="Human Resources")
            roles = st.multiselect(
                "Allowed Roles",
                ["employee", "manager", "hr", "administrator"],
                default=["hr", "administrator"],
            )
            if uploaded is not None and st.button("Ingest Document"):
                suffix = Path(uploaded.name).suffix.lower()
                if suffix not in {".pdf", ".md", ".txt"}:
                    st.error("Unsupported file format.")
                elif not roles:
                    st.error("Select at least one authorized role before ingesting a document.")
                else:
                    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(uploaded.name).name)
                    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tf:
                        tf.write(uploaded.getbuffer())
                        tmp_path = Path(tf.name)
                    try:
                        dest = BASE_DIR / "data" / "documents" / safe_name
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
                        st.success(f"Document processed: {res['filename']} ({res['status']}, {res['chunk_count']} chunks).")
                        st.rerun()
                    except CopilotError as exc:
                        st.error(f"Ingestion failed: {exc}")
                    finally:
                        tmp_path.unlink(missing_ok=True)

        with col_del:
            st.subheader("Remove Document from Index")
            if docs:
                del_choice = st.selectbox(
                    "Select Document to Remove",
                    options=[d.doc_id for d in docs],
                )
                if st.button("Delete Selected Document"):
                    if rag.delete_document(del_choice):
                        record_audit_event(
                            action="document_deleted",
                            resource_type="document",
                            resource_id=del_choice,
                            status="success",
                            user=user,
                            settings=settings,
                        )
                        st.success(f"Removed `{del_choice}` from ChromaDB and document registry.")
                        st.rerun()
                    else:
                        st.warning("Document could not be found.")


def render_database_assistant(user: UserContext, settings: Settings) -> None:
    require_permission(user, "query_database")
    render_page_header(
        "Secure Database Assistant",
        "AST-validated read-only SELECT queries via sqlglot with allowlists, row scoping, and timeouts.",
        badge=f"Role Scope: {user.role.upper()} | Max Rows: {settings.sql_max_rows}",
    )

    with st.expander("Authorized Schema for Your Role"):
        st.code(get_schema_description_for_role(user.role), language="text")

    mode = st.radio("Query Mode", ["Natural Language -> SQL", "Direct Read-Only SQL"], horizontal=True)
    if mode == "Natural Language -> SQL":
        nl_q = st.text_input("Ask a structured data question", placeholder="e.g., Count projects by overall health")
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
        if not st.button("Execute Safe SQL", type="primary"):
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
                st.dataframe(df, width="stretch", hide_index=True)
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
    render_page_header(
        "Leave & Workflow Management",
        "Submit leave requests with balance/overlap validation and track manager approvals.",
    )

    balances = list_leave_balances_for_user(user, settings)
    if balances:
        cols = st.columns(len(balances))
        for col, bal in zip(cols, balances):
            col.metric(
                f"{bal['leave_type']} Leave ({bal['year']})",
                f"{bal['remaining_days']} days left",
                f"Used {bal['used_days']} of {bal['allocated_days']}",
            )
    else:
        st.info("No leave balance records found for your profile.")

    c_form, c_hist = st.columns([1, 1.4])
    with c_form:
        st.subheader("Submit Leave Request")
        with st.form("submit_leave_form"):
            ltype = st.selectbox("Leave Type", ["Casual", "Sick", "Earned"])
            d1, d2 = st.columns(2)
            s_date = d1.date_input("Start Date", value=date.today() + timedelta(days=7))
            e_date = d2.date_input("End Date", value=date.today() + timedelta(days=8))
            reason = st.text_input("Reason", placeholder="Brief reason for leave")
            if st.form_submit_button("Submit Request", type="primary"):
                try:
                    res = submit_leave_request(user, ltype, s_date, e_date, reason, settings)
                    st.success(
                        f"Submitted `{res['request_code']}` ({res['days']} day(s)). Status: **pending_approval**."
                    )
                except (WorkflowError, AuthorizationError) as exc:
                    st.error(str(exc))

    with c_hist:
        st.subheader("Leave Request History")
        reqs = list_leave_requests_for_user(user, settings=settings)
        if not reqs:
            st.info("No leave requests found.")
        else:
            st.dataframe(pd.DataFrame(reqs), width="stretch", hide_index=True)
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

    render_page_header(
        "Human Approval Center",
        "LangGraph human-in-the-loop gate: only authorized human approvers can approve or reject requests.",
        badge="Self-approval blocked server-side",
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
                    f"**{req['request_code']}** — {req['employee_name']}  \n"
                    f"Type: `{req['leave_type']}` | Dates: `{req['start_date']}` to `{req['end_date']}` (**{req['days']} day(s)**)"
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
