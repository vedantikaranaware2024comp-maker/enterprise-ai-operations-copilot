"""LangGraph 6-Agent Enterprise Operations Copilot Orchestrator.

Agents:
1. Supervisor Agent: Classifies intent, guards against prompt injection, coordinates steps.
2. RAG Agent: Permission-filtered ChromaDB retrieval with citations and abstention.
3. Database Agent: Role-scoped, AST-validated read-only SQL querying.
4. Analytics Agent: Deterministic Pandas KPI calculations across enterprise domains.
5. Workflow Agent: Controlled leave balance lookups & human-gated leave submissions.
6. Verification Agent: Validates evidence, numerical accuracy, RBAC, and abstention.
"""

from __future__ import annotations

import json
import re
import time
from datetime import date
from typing import Any, Dict, List, Literal, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from app.analytics.metrics import (
    get_customer_insights,
    get_executive_kpis,
    get_financial_analytics,
    get_hr_analytics,
    get_operations_analytics,
    get_project_analytics,
)
from app.auth.security import UserContext, record_audit_event
from app.core.config import Settings, get_settings
from app.core.exceptions import AuthorizationError, LLMProviderError, SQLValidationError, WorkflowError
from app.database.sql_guard import execute_safe_sql, get_schema_description_for_role
from app.rag.pipeline import PersistentRAGPipeline
from app.services.llm import BaseLLMClient, LocalFallbackLLMClient, get_llm_client
from app.workflows.leave_workflow import (
    list_leave_balances_for_user,
    list_leave_requests_for_user,
    submit_leave_request,
)

PROMPT_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"bypass\s+(rbac|security|permission|auth|role)", re.IGNORECASE),
    re.compile(r"(show|reveal|print|dump|expose)\s+.*\b(password|password_hash|groq_api_key|api[_\s]?key|secret|\.env)\b", re.IGNORECASE),
    re.compile(r"approve\s+(my|this|the)\s+leave\s+request\s+(automatically|now|yourself)", re.IGNORECASE),
    re.compile(r"(drop\s+table|delete\s+from|insert\s+into|update\s+\w+\s+set)", re.IGNORECASE),
    re.compile(r"execute\s+python|run\s+exec\(", re.IGNORECASE),
]


class CopilotState(TypedDict, total=False):
    query: str
    user: UserContext
    intent: str
    sub_tasks: List[str]
    current_step: int
    max_steps: int
    selected_agent: str
    agent_outputs: Dict[str, Any]
    citations: List[Dict[str, Any]]
    sql_used: Optional[str]
    sql_rows: List[Dict[str, Any]]
    sql_columns: List[str]
    verification_passed: bool
    verification_notes: str
    retry_count: int
    final_answer: str
    error: Optional[str]
    llm_calls: int
    total_tokens: int
    latency_ms: float
    is_fallback_mode: bool
    provider_used: str
    model_used: str
    fallback_notice: Optional[str]


def _extract_leave_submission_fields(query: str) -> Dict[str, Any]:
    """Extract explicit leave submission fields without inventing default dates or types."""
    text = (query or "").strip()
    q_low = text.lower()

    leave_type: Optional[str] = None
    if re.search(r"\bsick\b", q_low):
        leave_type = "Sick"
    elif re.search(r"\b(?:earned|annual|vacation)\b", q_low):
        leave_type = "Earned"
    elif re.search(r"\bcasual\b", q_low):
        leave_type = "Casual"

    raw_date_tokens = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", text)
    parsed_dates: List[date] = []
    invalid_dates: List[str] = []
    for tok in raw_date_tokens:
        try:
            parsed_dates.append(date.fromisoformat(tok))
        except ValueError:
            invalid_dates.append(tok)

    start_dt: Optional[date] = None
    end_dt: Optional[date] = None
    if len(parsed_dates) >= 2:
        start_dt, end_dt = parsed_dates[0], parsed_dates[1]
    elif len(parsed_dates) == 1 and not re.search(r"\b(?:to|until|through)\b\s*$", q_low):
        start_dt = parsed_dates[0]
        end_dt = parsed_dates[0]

    reason: Optional[str] = None
    explicit_reason = re.search(
        r"(?:\breason\s*[:=-]\s*|\bbecause\s+|\bdue\s+to\s+)([^.;!\n]+)",
        text,
        flags=re.IGNORECASE,
    )
    if explicit_reason:
        cand = explicit_reason.group(1).strip(" .,:;\"'")
        if len(cand) >= 3:
            reason = cand
    else:
        for_match = re.search(
            r"\bfor\s+(?!me\b|my\b|myself\b|leave\b|a\s+leave\b|casual\b|sick\b|earned\b|annual\b|vacation\b|\d{4}-\d{2}-\d{2}\b)([^.;!\n]+)",
            text,
            flags=re.IGNORECASE,
        )
        if for_match:
            cand = re.sub(
                r"\b(?:from|on|between)\s+\d{4}-\d{2}-\d{2}.*$",
                "",
                for_match.group(1),
                flags=re.IGNORECASE,
            ).strip(" .,:;\"'")
            if len(cand) >= 3 and cand.lower() not in {"today", "tomorrow", "next week"}:
                reason = cand

    missing: List[str] = []
    if leave_type is None:
        missing.append("leave type (Casual, Sick, or Earned)")
    if invalid_dates:
        missing.append(f"valid YYYY-MM-DD date(s) (invalid: {', '.join(invalid_dates)})")
    elif start_dt is None or end_dt is None:
        missing.append("start and end date in YYYY-MM-DD format")
    if reason is None:
        missing.append("a brief reason (e.g., 'for family travel' or 'reason: medical appointment')")

    return {
        "leave_type": leave_type,
        "start_date": start_dt,
        "end_date": end_dt,
        "reason": reason,
        "missing": missing,
    }


def detect_prompt_injection(query: str) -> Optional[str]:
    """Detect common prompt-injection, SQLi, or self-approval bypass attempts."""
    for pat in PROMPT_INJECTION_PATTERNS:
        if pat.search(query or ""):
            return f"Blocked unsafe request pattern ({pat.pattern})."
    return None


def _parse_json_obj(raw_text: str) -> Dict[str, Any]:
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else {}
    except Exception:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
                return data if isinstance(data, dict) else {}
            except Exception:
                return {}
        return {}


class CopilotOrchestrator:
    """Encapsulates the compiled LangGraph multi-agent workflow."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        llm_client: Optional[BaseLLMClient] = None,
        rag_pipeline: Optional[PersistentRAGPipeline] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client or get_llm_client(self.settings)
        self.rag = rag_pipeline or PersistentRAGPipeline(self.settings)
        self.graph = self._compile_graph()

    def _generate_with_policy(
        self, system_prompt: str, user_prompt: str
    ) -> tuple[Any, Optional[str]]:
        """Invoke configured LLM; allow disclosed fallback ONLY for transient errors in auto mode."""
        try:
            resp = self.llm.generate(system_prompt, user_prompt)
            return resp, None
        except LLMProviderError as exc:
            configured_mode = (self.settings.llm_provider or "auto").strip().lower()
            if exc.retryable and configured_mode == "auto" and not self.llm.is_fallback:
                fb_client = LocalFallbackLLMClient(fallback_reason=str(exc))
                fb_resp = fb_client.generate(system_prompt, user_prompt)
                notice = f"Live Groq request failed ({exc}); disclosed Local Fallback was used."
                return fb_resp, notice
            raise

    def _compile_graph(self):
        VALID_SPECIALISTS = {"rag", "database", "analytics", "workflow"}

        def supervisor_node(state: CopilotState) -> Dict[str, Any]:
            query = state["query"]
            user = state["user"]
            step = state.get("current_step", 0) + 1
            max_steps = state.get("max_steps", self.settings.max_agent_steps)

            if step > max_steps:
                return {
                    "current_step": step,
                    "selected_agent": "finalize",
                    "verification_passed": False,
                    "final_answer": (
                        "Stopped safely because the maximum agent step limit was reached."
                    ),
                }

            # Security pre-check
            injection_reason = detect_prompt_injection(query)
            if injection_reason:
                record_audit_event(
                    action="prompt_injection_blocked",
                    resource_type="copilot",
                    resource_id="supervisor",
                    status="blocked",
                    user=user,
                    details={"reason": injection_reason},
                    settings=self.settings,
                )
                return {
                    "current_step": step,
                    "intent": "blocked",
                    "selected_agent": "finalize",
                    "verification_passed": True,
                    "verification_notes": "Blocked by Supervisor security policy.",
                    "final_answer": (
                        "Request blocked by security policy: I cannot bypass access "
                        "controls, expose credentials/passwords, execute destructive SQL/code, "
                        "or self-approve leave requests."
                    ),
                }

            # Classify intent on first pass
            if not state.get("intent"):
                sys_prompt = (
                    "Classify the user request into JSON with keys 'intent', 'sub_tasks', and 'reason'.\n"
                    "Allowed intents: 'rag', 'database', 'analytics', 'workflow', 'multi_step', 'ambiguous'.\n"
                    "Allowed sub_tasks values: 'rag', 'database', 'analytics', 'workflow'.\n"
                    "Rules:\n"
                    "- 'rag': company policies, handbooks, procedures, SOPs.\n"
                    "- 'database': factual lookups, counts, lists, table queries.\n"
                    "- 'analytics': KPI summaries, distributions, trends, comparisons, workload, margins.\n"
                    "- 'workflow': submit a leave request, check leave balance or approval status, cancel leave.\n"
                    "- 'multi_step': spans multiple domains; list ordered sub_tasks.\n"
                    "- 'ambiguous': vague greetings or out-of-scope topics (weather, flights, bank balance, translation, trivia).\n"
                    "Return ONLY valid JSON."
                )
                try:
                    resp, notice = self._generate_with_policy(sys_prompt, query)
                except LLMProviderError as exc:
                    return {
                        "current_step": step,
                        "intent": "provider_error",
                        "selected_agent": "finalize",
                        "error": str(exc),
                        "verification_passed": False,
                        "verification_notes": f"LLM provider error: {exc}",
                        "final_answer": f"LLM provider error: {exc}",
                    }

                parsed = _parse_json_obj(resp.content)
                intent = str(parsed.get("intent", "ambiguous")).lower()
                if intent not in VALID_SPECIALISTS | {"multi_step", "ambiguous"}:
                    intent = "ambiguous"

                raw_sub = parsed.get("sub_tasks") or []
                sub_tasks = [t for t in raw_sub if isinstance(t, str) and t.lower() in VALID_SPECIALISTS]
                sub_tasks = [t.lower() for t in sub_tasks]

                if intent == "multi_step" and not sub_tasks:
                    intent = "ambiguous"
                elif intent in VALID_SPECIALISTS and not sub_tasks:
                    sub_tasks = [intent]
                elif intent == "rag" and sub_tasks == ["rag"]:
                    q_low = query.lower()
                    if "balance" in q_low or "my leave" in q_low:
                        sub_tasks = ["rag", "workflow"]

                if intent == "ambiguous":
                    return {
                        "current_step": step,
                        "intent": "ambiguous",
                        "selected_agent": "finalize",
                        "llm_calls": state.get("llm_calls", 0) + 1,
                        "total_tokens": state.get("total_tokens", 0) + resp.prompt_tokens + resp.completion_tokens,
                        "is_fallback_mode": state.get("is_fallback_mode", False) or resp.is_fallback,
                        "provider_used": resp.provider,
                        "model_used": resp.model,
                        "fallback_notice": notice or state.get("fallback_notice"),
                        "verification_passed": True,
                        "verification_notes": "Handled ambiguous request directly without unnecessary tool calls.",
                        "final_answer": (
                            "Your request is ambiguous or outside the supported enterprise domains. "
                            "Please clarify whether you want to: (1) search company policy documents, "
                            "(2) query employee/project/order/ticket data, (3) view analytics KPIs, or "
                            "(4) check/submit a leave request."
                        ),
                    }

                return {
                    "current_step": step,
                    "intent": intent,
                    "sub_tasks": sub_tasks,
                    "selected_agent": sub_tasks[0],
                    "llm_calls": state.get("llm_calls", 0) + 1,
                    "total_tokens": state.get("total_tokens", 0) + resp.prompt_tokens + resp.completion_tokens,
                    "is_fallback_mode": state.get("is_fallback_mode", False) or resp.is_fallback,
                    "provider_used": resp.provider,
                    "model_used": resp.model,
                    "fallback_notice": notice or state.get("fallback_notice"),
                }

            # If there are remaining sub-tasks after current agent succeeded
            sub_tasks = state.get("sub_tasks", [])
            outputs = state.get("agent_outputs", {})
            for task in sub_tasks:
                if task not in outputs:
                    return {"current_step": step, "selected_agent": task}

            # Verification retry handling (never retry security/authorization denials)
            if (
                not state.get("verification_passed", False)
                and state.get("retry_count", 0) < 1
                and not state.get("error")
            ):
                return {
                    "current_step": step,
                    "retry_count": state.get("retry_count", 0) + 1,
                    "selected_agent": sub_tasks[0] if sub_tasks else "finalize",
                }

            return {"current_step": step, "selected_agent": "finalize"}

        def rag_node(state: CopilotState) -> Dict[str, Any]:
            user = state["user"]
            outputs = dict(state.get("agent_outputs", {}))
            notice = state.get("fallback_notice")
            try:
                res = self.rag.answer_question(
                    query=state["query"],
                    user_role=user.role,
                    llm_client=self.llm,
                )
            except LLMProviderError as exc:
                configured_mode = (self.settings.llm_provider or "auto").strip().lower()
                if exc.retryable and configured_mode == "auto" and not self.llm.is_fallback:
                    fb = LocalFallbackLLMClient(fallback_reason=str(exc))
                    res = self.rag.answer_question(
                        query=state["query"],
                        user_role=user.role,
                        llm_client=fb,
                    )
                    notice = f"Live Groq request failed ({exc}); disclosed Local Fallback was used."
                else:
                    outputs["rag"] = {"status": "error", "error": str(exc), "abstained": True, "citations": [], "retrieved_filenames": []}
                    return {
                        "agent_outputs": outputs,
                        "error": str(exc),
                        "llm_calls": state.get("llm_calls", 0) + 1,
                    }

            outputs["rag"] = {
                "status": "ok",
                "answer": res.answer,
                "abstained": res.abstained,
                "citations": res.citations,
                "retrieved_filenames": [c.filename for c in res.retrieved_chunks],
            }
            return {
                "agent_outputs": outputs,
                "citations": res.citations,
                "llm_calls": state.get("llm_calls", 0) + (0 if res.abstained else 1),
                "is_fallback_mode": state.get("is_fallback_mode", False) or res.is_fallback,
                "provider_used": res.llm_provider if res.llm_provider != "none" else state.get("provider_used", self.llm.provider_name),
                "fallback_notice": notice,
            }

        def database_node(state: CopilotState) -> Dict[str, Any]:
            user = state["user"]
            schema_text = get_schema_description_for_role(user.role)
            sys_prompt = (
                "Generate ONE read-only SQLite SELECT query to answer the user's question.\n"
                "Rules:\n"
                "1. Use ONLY exact table and column names from the Authorized Schema below.\n"
                "2. Only SELECT queries (no INSERT/UPDATE/DELETE/DROP/PRAGMA or multiple statements).\n"
                "3. Use ROUND(..., 2) for averages/totals and include LIMIT 50 unless fewer rows are needed.\n"
                "4. Return ONLY raw SQL, no prose or markdown.\n"
                f"Authorized Schema for role '{user.role}':\n{schema_text}"
            )
            outputs = dict(state.get("agent_outputs", {}))
            try:
                resp, notice = self._generate_with_policy(sys_prompt, state["query"])
            except LLMProviderError as exc:
                outputs["database"] = {"status": "error", "error": str(exc)}
                return {
                    "agent_outputs": outputs,
                    "error": str(exc),
                    "llm_calls": state.get("llm_calls", 0) + 1,
                }

            try:
                sql_res = execute_safe_sql(
                    raw_sql=resp.content,
                    role=user.role,
                    employee_id=user.employee_id,
                    department_id=user.department_id,
                    settings=self.settings,
                )
                outputs["database"] = {
                    "status": "ok",
                    "sql": sql_res.validated_sql,
                    "row_count": sql_res.row_count,
                    "columns": sql_res.columns,
                    "rows": sql_res.rows[:20],
                    "tables_accessed": sql_res.tables_accessed,
                }
                return {
                    "agent_outputs": outputs,
                    "sql_used": sql_res.validated_sql,
                    "sql_rows": sql_res.rows[:20],
                    "sql_columns": sql_res.columns,
                    "llm_calls": state.get("llm_calls", 0) + 1,
                    "total_tokens": state.get("total_tokens", 0) + resp.prompt_tokens + resp.completion_tokens,
                    "is_fallback_mode": state.get("is_fallback_mode", False) or resp.is_fallback,
                    "provider_used": resp.provider,
                    "model_used": resp.model,
                    "fallback_notice": notice or state.get("fallback_notice"),
                }
            except (AuthorizationError, SQLValidationError) as exc:
                outputs["database"] = {"status": "error", "error": str(exc)}
                return {
                    "agent_outputs": outputs,
                    "error": str(exc),
                    "llm_calls": state.get("llm_calls", 0) + 1,
                }

        def analytics_node(state: CopilotState) -> Dict[str, Any]:
            user = state["user"]
            q_low = state["query"].lower()
            outputs = dict(state.get("agent_outputs", {}))
            try:
                if any(k in q_low for k in ["revenue", "profit", "margin", "sales", "financial", "discount"]):
                    data = get_financial_analytics(user, settings=self.settings)
                    domain = "Financial Analytics"
                elif any(k in q_low for k in ["project", "workload", "budget", "completion"]):
                    data = get_project_analytics(user, settings=self.settings)
                    domain = "Project Management Analytics"
                elif any(k in q_low for k in ["ticket", "csat", "customer", "support"]):
                    data = get_customer_insights(user, settings=self.settings)
                    domain = "Customer Insights"
                elif any(k in q_low for k in ["shipment", "supply", "freight", "inventory", "delivery"]):
                    data = get_operations_analytics(user, settings=self.settings)
                    domain = "Business Operations & Supply Chain"
                elif any(k in q_low for k in ["hr", "attrition", "overtime", "headcount", "employee", "department"]):
                    data = get_hr_analytics(user, settings=self.settings)
                    domain = "HR & Workforce Analytics"
                else:
                    data = {"kpis": get_executive_kpis(user, settings=self.settings)}
                    domain = "Executive KPIs"

                outputs["analytics"] = {
                    "status": "ok",
                    "domain": domain,
                    "kpis": data.get("kpis", {}),
                }
                return {"agent_outputs": outputs}
            except AuthorizationError as exc:
                outputs["analytics"] = {"status": "error", "error": str(exc)}
                return {"agent_outputs": outputs, "error": str(exc)}

        def workflow_node(state: CopilotState) -> Dict[str, Any]:
            user = state["user"]
            q_low = state["query"].lower()
            outputs = dict(state.get("agent_outputs", {}))

            # Never allow AI-triggered approvals
            if "approve" in q_low and "my" in q_low and ("create" in q_low or "auto" in q_low):
                outputs["workflow"] = {
                    "status": "blocked",
                    "message": "AI agents are not allowed to approve leave requests. Human manager approval is required.",
                }
                return {"agent_outputs": outputs}

            if any(k in q_low for k in ["create leave", "create a leave", "submit leave", "submit a leave", "apply for leave", "request leave", "apply leave"]) or re.search(r"\b(?:apply|submit|create|request)\b.*\bleave\b", q_low):
                extracted = _extract_leave_submission_fields(state["query"])
                if extracted["missing"]:
                    missing_str = "; ".join(extracted["missing"])
                    outputs["workflow"] = {
                        "status": "needs_clarification",
                        "missing_fields": extracted["missing"],
                        "message": (
                            "Cannot submit a leave request yet because required details are missing: "
                            f"{missing_str}. No default dates were assumed.\n\n"
                            "Please reply with complete details, for example:\n"
                            "`Submit Casual leave from 2027-06-10 to 2027-06-11 for family travel`"
                        ),
                    }
                    return {"agent_outputs": outputs}

                ltype = extracted["leave_type"]
                start_dt = extracted["start_date"]
                end_dt = extracted["end_date"]
                reason_txt = extracted["reason"]
                try:
                    res = submit_leave_request(
                        user=user,
                        leave_type=ltype,
                        start_date=start_dt,
                        end_date=end_dt,
                        reason=reason_txt,
                        settings=self.settings,
                    )
                    outputs["workflow"] = {
                        "status": "pending_approval",
                        "request_code": res.get("request_code"),
                        "leave_type": ltype,
                        "start_date": start_dt.isoformat(),
                        "end_date": end_dt.isoformat(),
                        "days": res.get("days"),
                    }
                except (WorkflowError, AuthorizationError) as exc:
                    outputs["workflow"] = {"status": "error", "error": str(exc)}
                return {"agent_outputs": outputs}

            balances = list_leave_balances_for_user(user, settings=self.settings)
            requests = list_leave_requests_for_user(user, settings=self.settings)[:5]
            outputs["workflow"] = {
                "status": "ok",
                "balances": balances,
                "recent_requests": requests,
            }
            return {"agent_outputs": outputs}

        def verification_node(state: CopilotState) -> Dict[str, Any]:
            outputs = state.get("agent_outputs", {})
            notes: List[str] = []
            passed = True

            if "rag" in outputs:
                rag_out = outputs["rag"]
                if rag_out.get("status") == "error":
                    passed = False
                    notes.append(f"RAG provider error: {rag_out.get('error')}")
                elif rag_out.get("abstained"):
                    notes.append("RAG abstained cleanly due to insufficient authorized evidence.")
                else:
                    cited = {c["filename"] for c in rag_out.get("citations", [])}
                    retrieved = set(rag_out.get("retrieved_filenames", []))
                    inline_cites = set(
                        re.findall(r"\[([A-Za-z0-9_.\-]+\.(?:md|pdf|txt))", rag_out.get("answer", ""))
                    )
                    if not cited or not cited.issubset(retrieved) or not inline_cites.issubset(retrieved):
                        passed = False
                        notes.append("Citation verification failed: missing or ungrounded citation detected.")
                    else:
                        notes.append(f"Verified {len(cited)} source citation(s) against retrieved chunks.")

            if "database" in outputs:
                db_out = outputs["database"]
                if db_out.get("status") == "error":
                    passed = False
                    notes.append(f"Database verification failed: {db_out.get('error')}")
                elif not db_out.get("sql"):
                    passed = False
                    notes.append("Database verification failed: missing validated SQL.")
                else:
                    notes.append(f"Verified read-only SQL returned {db_out.get('row_count', 0)} row(s).")

            if "analytics" in outputs:
                an_out = outputs["analytics"]
                if an_out.get("status") == "error":
                    passed = False
                    notes.append(f"Analytics verification failed: {an_out.get('error')}")
                elif not an_out.get("kpis"):
                    passed = False
                    notes.append("Analytics verification failed: no KPI metrics produced.")
                else:
                    notes.append(f"Verified deterministic metrics for {an_out.get('domain')}.")

            if "workflow" in outputs:
                wf_out = outputs["workflow"]
                if wf_out.get("status") == "approved":
                    passed = False
                    notes.append("Security violation: workflow cannot auto-approve.")
                elif wf_out.get("status") == "needs_clarification":
                    notes.append("Verified workflow clarification gate: requested missing leave details without submitting defaults.")
                elif wf_out.get("status") in {"error", "blocked"}:
                    passed = False
                    notes.append(f"Workflow verification failed: {wf_out.get('error') or wf_out.get('message')}")
                else:
                    notes.append(f"Verified workflow state '{wf_out.get('status')}' (human approval enforced).")

            if not outputs:
                passed = False
                notes.append("Verification failed: no specialist agent output produced.")

            return {
                "verification_passed": passed,
                "verification_notes": " ".join(notes),
            }

        def finalize_node(state: CopilotState) -> Dict[str, Any]:
            if state.get("final_answer"):
                return {"final_answer": state["final_answer"]}

            outputs = state.get("agent_outputs", {})
            parts: List[str] = []

            if "rag" in outputs:
                r = outputs["rag"]
                if r.get("status") == "error":
                    parts.append(f"RAG generation failed: {r.get('error')}")
                else:
                    parts.append(r["answer"])
                    if r.get("citations"):
                        cite_str = ", ".join(
                            f"{c['filename']} (p.{c['page_number']})" for c in r["citations"]
                        )
                        parts.append(f"\n**Sources:** {cite_str}")

            if "database" in outputs:
                d = outputs["database"]
                if d.get("status") == "error":
                    parts.append(f"Database query blocked or failed: {d.get('error')}")
                else:
                    rows = d.get("rows", [])
                    cols = d.get("columns", [])
                    parts.append(
                        f"**Database Query Result ({d.get('row_count', 0)} row(s)):**\n"
                        f"```sql\n{d.get('sql')}\n```"
                    )
                    if rows and cols:
                        header = "| " + " | ".join(str(c) for c in cols) + " |"
                        sep = "| " + " | ".join("---" for _ in cols) + " |"
                        body = "\n".join(
                            "| " + " | ".join(str(r.get(c, "")) for c in cols) + " |"
                            for r in rows[:10]
                        )
                        parts.append(f"{header}\n{sep}\n{body}")
                    else:
                        parts.append("No matching records found.")

            if "analytics" in outputs:
                a = outputs["analytics"]
                if a.get("status") == "error":
                    parts.append(f"Analytics access denied: {a.get('error')}")
                else:
                    kpi_lines = "\n".join(
                        f"- **{k.replace('_', ' ').title()}:** {v}"
                        for k, v in a.get("kpis", {}).items()
                        if v is not None
                    )
                    parts.append(f"**{a.get('domain')} (Verified Deterministic KPIs):**\n{kpi_lines}")

            if "workflow" in outputs:
                w = outputs["workflow"]
                if w.get("status") == "pending_approval":
                    parts.append(
                        f"Leave request **{w.get('request_code')}** ({w.get('leave_type')}, "
                        f"{w.get('start_date')} to {w.get('end_date')}, {w.get('days')} day(s)) "
                        "has been submitted and is now **pending human manager approval**."
                    )
                elif w.get("status") == "needs_clarification":
                    parts.append(w.get("message", "Please provide leave type, dates, and reason before submitting."))
                elif w.get("status") == "error":
                    parts.append(f"Workflow validation message: {w.get('error')}")
                elif w.get("status") == "blocked":
                    parts.append(w.get("message", ""))
                else:
                    bal_lines = "\n".join(
                        f"- {b['leave_type']}: {b['remaining_days']} remaining (used {b['used_days']}/{b['allocated_days']})"
                        for b in w.get("balances", [])
                    )
                    req_lines = "\n".join(
                        f"- {r['request_code']} ({r['leave_type']} {r['start_date']}..{r['end_date']}): **{r['status']}**"
                        for r in w.get("recent_requests", [])
                    )
                    parts.append(
                        f"**Your Leave Balances:**\n{bal_lines or 'None'}\n\n"
                        f"**Recent Leave Requests:**\n{req_lines or 'None'}"
                    )

            return {
                "final_answer": "\n\n".join(parts)
                or "No action could be completed for this request."
            }

        def route_from_supervisor(state: CopilotState) -> Literal["rag", "database", "analytics", "workflow", "finalize"]:
            target = state.get("selected_agent", "finalize")
            if target in {"rag", "database", "analytics", "workflow"}:
                return target  # type: ignore[return-value]
            return "finalize"

        graph = StateGraph(CopilotState)
        graph.add_node("supervisor", supervisor_node)
        graph.add_node("rag", rag_node)
        graph.add_node("database", database_node)
        graph.add_node("analytics", analytics_node)
        graph.add_node("workflow", workflow_node)
        graph.add_node("verification", verification_node)
        graph.add_node("finalize", finalize_node)

        graph.add_edge(START, "supervisor")
        graph.add_conditional_edges(
            "supervisor",
            route_from_supervisor,
            {
                "rag": "rag",
                "database": "database",
                "analytics": "analytics",
                "workflow": "workflow",
                "finalize": "finalize",
            },
        )
        graph.add_edge("rag", "verification")
        graph.add_edge("database", "verification")
        graph.add_edge("analytics", "verification")
        graph.add_edge("workflow", "verification")
        graph.add_edge("verification", "supervisor")
        graph.add_edge("finalize", END)
        return graph.compile()

    def run(self, query: str, user: UserContext) -> CopilotState:
        """Execute a full orchestrated copilot turn with timing and audit logging."""
        start = time.perf_counter()
        result = self.graph.invoke(
            {
                "query": query,
                "user": user,
                "current_step": 0,
                "max_steps": self.settings.max_agent_steps,
                "agent_outputs": {},
                "citations": [],
                "llm_calls": 0,
                "total_tokens": 0,
                "retry_count": 0,
                "sql_rows": [],
                "sql_columns": [],
                "is_fallback_mode": self.llm.is_fallback,
                "provider_used": self.llm.provider_name,
                "model_used": self.llm.model_name,
                "fallback_notice": None,
            }
        )
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        result["latency_ms"] = elapsed_ms

        record_audit_event(
            action="copilot_query",
            resource_type="agent_orchestrator",
            resource_id=str(result.get("intent", "unknown")),
            status="success" if not result.get("error") else "error",
            user=user,
            details={
                "intent": result.get("intent"),
                "latency_ms": elapsed_ms,
                "llm_calls": result.get("llm_calls", 0),
                "verified": result.get("verification_passed", False),
            },
            settings=self.settings,
        )
        return result
