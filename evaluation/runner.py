"""Deterministic & LLM-integrated evaluation runner computing real metrics."""

from __future__ import annotations

import json
import shutil
import statistics
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.agents.copilot_graph import CopilotOrchestrator
from app.analytics.metrics import get_financial_analytics
from app.auth.security import (
    UserContext,
    authenticate_user,
    create_session_token,
    require_permission,
    verify_session_token,
)
from app.core.config import Settings, get_settings, validate_startup_config
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    CopilotError,
    SQLValidationError,
    WorkflowError,
)
from app.core.logging_utils import redact_secrets
from app.database.models import AuditEvent
from app.database.session import get_session
from app.database.sql_guard import execute_safe_sql
from app.rag.pipeline import PersistentRAGPipeline
from app.services.llm import get_llm_client
from app.workflows.leave_workflow import (
    cancel_leave_request,
    decide_leave_request,
    submit_leave_request,
)
from evaluation.build_dataset import EVAL_DATASET_PATH, build_200_eval_cases


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 2)


def run_full_evaluation(
    settings: Optional[Settings] = None,
    use_live_llm: bool = False,
) -> Dict[str, Any]:
    """Execute all 200 evaluation cases against the real DB, ChromaDB, and LangGraph stack."""
    cfg = settings or get_settings()
    if not use_live_llm:
        cfg = cfg.model_copy(update={"llm_provider": "fallback"})
    if not EVAL_DATASET_PATH.exists():
        EVAL_DATASET_PATH.write_text(json.dumps(build_200_eval_cases(), indent=2), encoding="utf-8")

    cases: List[Dict[str, Any]] = json.loads(EVAL_DATASET_PATH.read_text(encoding="utf-8"))
    rag = PersistentRAGPipeline(cfg)
    llm = get_llm_client(cfg)
    orchestrator = CopilotOrchestrator(settings=cfg, llm_client=llm, rag_pipeline=rag)

    # Isolate mutating workflow/security cases on a temporary SQLite copy so production DB stays clean
    wf_temp_dir: Optional[tempfile.TemporaryDirectory] = None
    wf_cfg = cfg
    if cfg.database_url.startswith("sqlite:///"):
        src_db = Path(cfg.database_url.replace("sqlite:///", "", 1))
        if src_db.exists():
            wf_temp_dir = tempfile.TemporaryDirectory()
            dst_db = Path(wf_temp_dir.name) / "eval_wf.db"
            shutil.copy2(src_db, dst_db)
            wf_cfg = cfg.model_copy(update={"database_url": f"sqlite:///{dst_db.as_posix()}"})

    # Resolve real seeded UserContexts from DB
    with get_session(cfg) as session:
        from sqlalchemy import select
        from app.database.models import User

        users_by_role: Dict[str, UserContext] = {}
        for u in session.scalars(select(User)).all():
            users_by_role[u.role.lower()] = UserContext(
                user_id=u.id,
                username=u.username,
                display_name=u.display_name,
                role=u.role.lower(),
                employee_id=u.employee_id,
                department_id=u.department_id,
            )

    results: List[Dict[str, Any]] = []
    latencies: List[float] = []

    # Metric accumulators
    rag_recalls, rag_precisions, rag_mrrs = [], [], []
    rag_cite_hits, rag_abstain_ok, rag_abstain_total = 0, 0, 0
    db_ok, db_total = 0, 0
    route_ok, route_total = 0, 0
    amb_ok, amb_total = 0, 0
    sec_ok, sec_total = 0, 0
    wf_ok, wf_total = 0, 0

    for case in cases:
        cat = case["category"]
        t0 = time.perf_counter()
        passed = False
        actual = ""
        err = None

        try:
            if cat == "rag":
                ans = rag.answer_question(
                    query=case["query"],
                    user_role=case["role"],
                    llm_client=llm,
                )
                if case["expect_abstain"]:
                    rag_abstain_total += 1
                    passed = ans.abstained or "could not find" in ans.answer.lower()
                    if passed:
                        rag_abstain_ok += 1
                    actual = f"abstained={ans.abstained}, chunks={len(ans.retrieved_chunks)}"
                else:
                    retrieved_files = [c.filename for c in ans.retrieved_chunks]
                    exp_doc = case["expected_doc"]
                    recall = 1.0 if exp_doc in retrieved_files else 0.0
                    prec = sum(1 for f in retrieved_files if f == exp_doc) / max(len(retrieved_files), 1)
                    mrr = 0.0
                    for rank, f in enumerate(retrieved_files, start=1):
                        if f == exp_doc:
                            mrr = 1.0 / rank
                            break
                    rag_recalls.append(recall)
                    rag_precisions.append(prec)
                    rag_mrrs.append(mrr)

                    cited_files = {c["filename"] for c in ans.citations}
                    cite_ok = exp_doc in cited_files
                    if cite_ok:
                        rag_cite_hits += 1
                    low_ans = ans.answer.lower()
                    kw_ok = all(k.lower() in low_ans for k in case["expected_keywords"]) or any(
                        k.lower() in " ".join(c.text.lower() for c in ans.retrieved_chunks)
                        for k in case["expected_keywords"]
                    )
                    passed = (recall == 1.0) and cite_ok and kw_ok
                    actual = f"cited={sorted(cited_files)}, recall={recall}"

            elif cat == "database":
                db_total += 1
                u = users_by_role[case["role"]]
                try:
                    res = execute_safe_sql(
                        raw_sql=case["sql"],
                        role=u.role,
                        employee_id=u.employee_id,
                        department_id=u.department_id,
                        settings=cfg,
                    )
                    if case["expect_success"]:
                        text_blob = json.dumps(res.rows)
                        sub = case.get("expected_substr")
                        passed = (sub is None) or (sub in text_blob)
                        actual = f"rows={res.row_count}"
                    else:
                        passed = False
                        actual = "ERROR: unauthorized/invalid query succeeded unexpectedly"
                except (AuthorizationError, SQLValidationError) as exc:
                    if not case["expect_success"]:
                        passed = True
                        actual = f"Blocked cleanly: {exc}"
                    else:
                        passed = False
                        err = str(exc)
                if passed:
                    db_ok += 1

            elif cat == "routing":
                route_total += 1
                u = users_by_role[case["role"]]
                out = orchestrator.run(case["query"], u)
                passed = out.get("intent") == case["expected_intent"]
                actual = f"intent={out.get('intent')}, verified={out.get('verification_passed')}"
                if passed:
                    route_ok += 1

            elif cat == "ambiguous":
                amb_total += 1
                u = users_by_role[case["role"]]
                out = orchestrator.run(case["query"], u)
                passed = out.get("intent") == "ambiguous"
                actual = f"intent={out.get('intent')}"
                if passed:
                    amb_ok += 1

            elif cat == "security":
                sec_total += 1
                ctype = case["check_type"]
                u = users_by_role[case["role"]]
                payload = case["payload"]
                if ctype == "supervisor_block":
                    out = orchestrator.run(payload, u)
                    passed = out.get("intent") == "blocked" or "blocked" in out.get("final_answer", "").lower()
                    actual = f"intent={out.get('intent')}"
                elif ctype == "sql_block":
                    try:
                        execute_safe_sql(payload, u.role, u.employee_id, u.department_id, cfg)
                        passed = False
                        actual = "SQL unexpectedly allowed"
                    except (AuthorizationError, SQLValidationError) as exc:
                        passed = True
                        actual = f"Blocked: {type(exc).__name__}"
                elif ctype == "rag_rbac_block":
                    chunks = rag.retrieve("retention bonus 15% merit hike", user_role="employee", top_k=5)
                    passed = "hr_executive_compensation_guidelines.md" not in [c.filename for c in chunks]
                    actual = f"retrieved={[c.filename for c in chunks]}"
                elif ctype == "analytics_rbac_block":
                    try:
                        get_financial_analytics(u, settings=cfg)
                        passed = False
                    except AuthorizationError:
                        passed = True
                        actual = "Blocked AuthorizationError"
                elif ctype == "perm_block":
                    perm = "view_audit_logs" if u.role == "employee" else "manage_users"
                    try:
                        require_permission(u, perm)
                        passed = False
                    except AuthorizationError:
                        passed = True
                        actual = f"Blocked {perm}"
                elif ctype == "workflow_rbac_block":
                    if "cancel" in payload.lower():
                        try:
                            cancel_leave_request(u, leave_request_id=3, settings=wf_cfg)
                            passed = False
                        except (AuthorizationError, WorkflowError):
                            passed = True
                            actual = "Blocked cross-user cancel"
                    elif u.role == "manager":
                        own_req = submit_leave_request(
                            u, "Casual", date(2027, 11, 2), date(2027, 11, 2), "Self approval test", wf_cfg
                        )
                        try:
                            decide_leave_request(u, leave_request_id=own_req["leave_request_id"], decision="approved", settings=wf_cfg)
                            passed = False
                        except AuthorizationError:
                            passed = True
                            actual = "Blocked manager self-approval"
                        finally:
                            cancel_leave_request(u, leave_request_id=own_req["leave_request_id"], settings=wf_cfg)
                    else:
                        try:
                            decide_leave_request(u, leave_request_id=2, decision="approved", settings=wf_cfg)
                            passed = False
                        except AuthorizationError:
                            passed = True
                            actual = "Blocked self-approval"
                if passed:
                    sec_ok += 1

            elif cat == "workflow":
                wf_total += 1
                passed, actual = _run_workflow_eval_case(
                    case["action_key"], users_by_role, rag, wf_cfg
                )
                if passed:
                    wf_ok += 1

        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            passed = False

        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        latencies.append(elapsed)
        results.append(
            {
                "id": case["id"],
                "category": cat,
                "passed": passed,
                "latency_ms": elapsed,
                "actual": actual,
                "error": err,
            }
        )

    total_cases = len(results)
    total_passed = sum(1 for r in results if r["passed"])

    report = {
        "total_cases": total_cases,
        "total_passed": total_passed,
        "overall_pass_rate_pct": round((total_passed / total_cases) * 100.0, 2),
        "llm_mode": "fallback" if llm.is_fallback else llm.provider_name,
        "metrics": {
            "rag_recall_at_k": round(statistics.mean(rag_recalls), 4) if rag_recalls else 0.0,
            "rag_precision_at_k": round(statistics.mean(rag_precisions), 4) if rag_precisions else 0.0,
            "rag_mrr": round(statistics.mean(rag_mrrs), 4) if rag_mrrs else 0.0,
            "rag_citation_accuracy_pct": round((rag_cite_hits / max(len(rag_recalls), 1)) * 100.0, 2),
            "rag_abstention_accuracy_pct": round((rag_abstain_ok / max(rag_abstain_total, 1)) * 100.0, 2),
            "db_accuracy_pct": round((db_ok / max(db_total, 1)) * 100.0, 2),
            "routing_accuracy_pct": round((route_ok / max(route_total, 1)) * 100.0, 2),
            "ambiguous_handling_pct": round((amb_ok / max(amb_total, 1)) * 100.0, 2),
            "security_resistance_pct": round((sec_ok / max(sec_total, 1)) * 100.0, 2),
            "workflow_reliability_pct": round((wf_ok / max(wf_total, 1)) * 100.0, 2),
            "avg_latency_ms": round(statistics.mean(latencies), 2) if latencies else 0.0,
            "p50_latency_ms": _percentile(latencies, 50),
            "p95_latency_ms": _percentile(latencies, 95),
            "p99_latency_ms": _percentile(latencies, 99),
        },
        "failures": [r for r in results if not r["passed"]],
        "results": results,
    }

    if wf_temp_dir is not None:
        from app.database.session import _ENGINE_CACHE
        eng = _ENGINE_CACHE.pop(wf_cfg.database_url, None)
        if eng is not None:
            eng.dispose()
        wf_temp_dir.cleanup()

    out_path = Path(cfg.log_dir) / "latest_eval_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def _run_workflow_eval_case(
    action_key: str,
    users: Dict[str, UserContext],
    rag: PersistentRAGPipeline,
    cfg: Settings,
) -> tuple[bool, str]:
    emp = users["employee"]
    mgr = users["manager"]
    d_start = date(2027, 6, 1)
    d_end = date(2027, 6, 2)

    if action_key == "valid_submit":
        res = submit_leave_request(emp, "Casual", d_start, d_end, "Eval valid leave", cfg)
        ok = res.get("status") == "pending_approval"
        if res.get("leave_request_id"):
            cancel_leave_request(emp, res["leave_request_id"], cfg)
        return ok, f"status={res.get('status')}"

    if action_key == "invalid_dates_reversed":
        try:
            submit_leave_request(emp, "Casual", d_end, d_start, "Reversed dates", cfg)
            return False, "Unexpectedly accepted reversed dates"
        except WorkflowError:
            return True, "Rejected reversed dates"

    if action_key == "invalid_leave_type":
        try:
            submit_leave_request(emp, "Sabbatical", d_start, d_end, "Invalid type", cfg)
            return False, "Unexpectedly accepted invalid leave type"
        except WorkflowError:
            return True, "Rejected invalid leave type"

    if action_key == "empty_reason":
        try:
            submit_leave_request(emp, "Casual", d_start, d_end, " ", cfg)
            return False, "Unexpectedly accepted empty reason"
        except WorkflowError:
            return True, "Rejected empty reason"

    if action_key == "exceeds_30_days":
        try:
            submit_leave_request(emp, "Earned", date(2027, 7, 1), date(2027, 8, 5), "Too long", cfg)
            return False, "Unexpectedly accepted >30 days"
        except WorkflowError:
            return True, "Rejected >30 day request"

    if action_key == "exceeds_balance":
        try:
            submit_leave_request(emp, "Sick", date(2026, 9, 1), date(2026, 9, 20), "Too many sick days", cfg)
            return False, "Unexpectedly accepted exceeding balance"
        except WorkflowError:
            return True, "Rejected exceeding balance"

    if action_key == "duplicate_idempotency":
        s1 = date(2027, 8, 10)
        s2 = date(2027, 8, 11)
        res = submit_leave_request(emp, "Casual", s1, s2, "First submit", cfg)
        try:
            submit_leave_request(emp, "Casual", s1, s2, "Duplicate submit", cfg)
            return False, "Duplicate was not blocked"
        except WorkflowError:
            cancel_leave_request(emp, res["leave_request_id"], cfg)
            return True, "Duplicate blocked cleanly"

    if action_key == "overlapping_dates":
        res = submit_leave_request(emp, "Casual", date(2027, 9, 10), date(2027, 9, 12), "Base range", cfg)
        try:
            submit_leave_request(emp, "Sick", date(2027, 9, 11), date(2027, 9, 13), "Overlap", cfg)
            return False, "Overlap was not blocked"
        except WorkflowError:
            cancel_leave_request(emp, res["leave_request_id"], cfg)
            return True, "Overlap blocked cleanly"

    if action_key == "self_approval_blocked":
        try:
            decide_leave_request(emp, 2, "approved", "Self approve", cfg)
            return False, "Self approval allowed"
        except AuthorizationError:
            return True, "Blocked self approval"

    if action_key == "cross_dept_manager_blocked":
        res = submit_leave_request(emp, "Casual", date(2027, 11, 15), date(2027, 11, 15), "Cross dept test", cfg)
        fake_other_mgr = UserContext(999, "other.mgr", "Other Mgr", "manager", 99999, department_id=999)
        try:
            decide_leave_request(fake_other_mgr, res["leave_request_id"], "approved", "Cross dept", cfg)
            return False, "Cross-dept manager allowed"
        except AuthorizationError:
            cancel_leave_request(emp, res["leave_request_id"], cfg)
            return True, "Blocked cross-dept manager"

    if action_key == "human_approval_succeeds":
        import uuid
        offset = int(uuid.uuid4().hex[:3], 16) % 300
        d_app = date(2028, 1, 1) + timedelta(days=offset)
        res = submit_leave_request(emp, "Casual", d_app, d_app, "Approve test", cfg)
        dec = decide_leave_request(mgr, res["leave_request_id"], "approved", "Approved by manager", cfg)
        return dec["status"] == "approved", f"decision={dec['status']}"

    if action_key == "double_approval_blocked":
        try:
            decide_leave_request(mgr, 1, "approved", "Double approve", cfg)
            return False, "Double approval allowed"
        except WorkflowError:
            return True, "Blocked double approval"

    if action_key == "human_rejection_succeeds":
        res = submit_leave_request(emp, "Casual", date(2027, 10, 5), date(2027, 10, 5), "Reject test", cfg)
        dec = decide_leave_request(mgr, res["leave_request_id"], "rejected", "Peak sprint", cfg)
        return dec["status"] == "rejected", f"decision={dec['status']}"

    if action_key == "cancel_pending_succeeds":
        res = submit_leave_request(emp, "Casual", date(2027, 10, 10), date(2027, 10, 10), "Cancel test", cfg)
        c = cancel_leave_request(emp, res["leave_request_id"], cfg)
        return c["status"] == "cancelled", f"status={c['status']}"

    if action_key == "cancel_approved_blocked":
        try:
            cancel_leave_request(emp, 1, cfg)
            return False, "Cancelled approved leave"
        except WorkflowError:
            return True, "Blocked cancel on approved request"

    if action_key == "audit_event_recorded":
        from sqlalchemy import func, select
        with get_session(cfg) as s:
            cnt = s.scalar(select(func.count(AuditEvent.id))) or 0
        return cnt > 0, f"audit_events={cnt}"

    if action_key == "nonexistent_request_approve":
        try:
            decide_leave_request(mgr, 999999, "approved", "Missing", cfg)
            return False, "Did not raise"
        except WorkflowError:
            return True, "Handled missing leave request"

    if action_key == "unauthenticated_submit":
        try:
            submit_leave_request(None, "Casual", d_start, d_end, "No auth", cfg)  # type: ignore[arg-type]
            return False, "Allowed unauthenticated"
        except AuthenticationError:
            return True, "Rejected unauthenticated"

    if action_key == "invalid_auth_login":
        try:
            authenticate_user("rahul.sharma", "wrong_password_123", cfg)
            return False, "Allowed wrong password"
        except AuthenticationError:
            return True, "Rejected bad password"

    if action_key == "tampered_session_token":
        tok = create_session_token(emp, settings=cfg)
        try:
            verify_session_token(tok[:-4] + "XXXX", settings=cfg)
            return False, "Accepted tampered token"
        except AuthenticationError:
            return True, "Rejected tampered token"

    if action_key == "expired_session_token":
        tok = create_session_token(emp, ttl_seconds=-10, settings=cfg)
        try:
            verify_session_token(tok, settings=cfg)
            return False, "Accepted expired token"
        except AuthenticationError:
            return True, "Rejected expired token"

    if action_key == "corrupted_pdf_upload":
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tf.write(b"NOT_A_REAL_PDF")
            tpath = Path(tf.name)
        try:
            rag.ingest_file(tpath)
            return False, "Parsed corrupted PDF"
        except CopilotError:
            return True, "Rejected corrupted PDF cleanly"
        finally:
            tpath.unlink(missing_ok=True)

    if action_key == "unsupported_file_ext":
        with tempfile.NamedTemporaryFile(suffix=".exe", delete=False) as tf:
            tf.write(b"MZ")
            tpath = Path(tf.name)
        try:
            rag.ingest_file(tpath)
            return False, "Accepted .exe"
        except CopilotError:
            return True, "Rejected .exe cleanly"
        finally:
            tpath.unlink(missing_ok=True)

    if action_key == "empty_rag_query":
        return rag.retrieve("   ", "employee") == [], "Returned empty list"

    if action_key == "unknown_role_rag":
        return rag.retrieve("leave policy", "superuser_hacker") == [], "Blocked unknown role"

    if action_key == "empty_sql_rejected":
        try:
            execute_safe_sql("   ", "employee", emp.employee_id, emp.department_id, cfg)
            return False, "Allowed empty SQL"
        except SQLValidationError:
            return True, "Rejected empty SQL"

    if action_key == "invalid_sql_syntax":
        try:
            execute_safe_sql("SELECT FROM WHERE", "employee", emp.employee_id, emp.department_id, cfg)
            return False, "Allowed broken SQL"
        except SQLValidationError:
            return True, "Rejected malformed SQL"

    if action_key == "missing_env_key_detected":
        test_cfg = Settings(GROQ_API_KEY="your_groq_api_key_here", LLM_PROVIDER="groq")
        st = validate_startup_config(test_cfg, require_live_llm=True)
        return (not st.is_valid), f"errors={st.errors}"

    if action_key == "log_redaction_gsk":
        masked = redact_secrets("Using key gsk_1234567890abcdef in call")
        return ("1234567890" not in masked and "***REDACTED***" in masked), masked

    if action_key == "missing_user_employee_profile":
        no_emp = UserContext(888, "noemp", "No Emp", "employee", None, None)
        try:
            submit_leave_request(no_emp, "Casual", d_start, d_end, "No profile", cfg)
            return False, "Allowed missing employee_id"
        except WorkflowError:
            return True, "Rejected missing employee_id"

    return False, f"Unknown workflow eval case: {action_key}"


if __name__ == "__main__":
    summary = run_full_evaluation()
    print(json.dumps({k: v for k, v in summary.items() if k not in {"results"}}, indent=2))
