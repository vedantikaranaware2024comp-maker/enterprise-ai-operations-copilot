"""Human-approved Leave Request Workflow built with LangGraph + SQLAlchemy."""

from __future__ import annotations

import hashlib
import uuid
from datetime import date
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import and_, select

from app.auth.security import UserContext, record_audit_event, require_permission
from app.core.config import Settings
from app.core.exceptions import AuthorizationError, WorkflowError
from app.database.models import ApprovalRecord, Employee, LeaveBalance, LeaveRequest
from app.database.session import get_session

VALID_LEAVE_TYPES = {"Casual", "Sick", "Earned"}
_CHECKPOINTER = MemorySaver()


class LeaveWorkflowState(TypedDict, total=False):
    employee_id: int
    leave_type: str
    start_date: str
    end_date: str
    days: int
    reason: str
    idempotency_key: str
    request_code: str
    leave_request_id: int
    approver_employee_id: Optional[int]
    status: str
    decision: Optional[str]
    decision_comment: Optional[str]
    actor_user_id: Optional[int]
    actor_role: Optional[str]
    error: Optional[str]


def compute_idempotency_key(
    employee_id: int,
    leave_type: str,
    start_date: date,
    end_date: date,
) -> str:
    """Deterministic key to prevent duplicate submissions for the same dates/type."""
    raw = f"{employee_id}:{leave_type}:{start_date.isoformat()}:{end_date.isoformat()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _build_leave_graph(settings: Optional[Settings] = None):
    def validate_and_create(state: LeaveWorkflowState) -> Dict[str, Any]:
        emp_id = int(state["employee_id"])
        ltype = state["leave_type"].strip().title()
        s_date = date.fromisoformat(state["start_date"])
        e_date = date.fromisoformat(state["end_date"])
        reason = (state.get("reason") or "").strip()

        if ltype not in VALID_LEAVE_TYPES:
            raise WorkflowError(
                f"Invalid leave type '{ltype}'. Allowed: {sorted(VALID_LEAVE_TYPES)}."
            )
        if e_date < s_date:
            raise WorkflowError("End date cannot be earlier than start date.")
        if not reason or len(reason) < 3:
            raise WorkflowError("Please provide a short reason for your leave request.")

        days = (e_date - s_date).days + 1
        if days > 30:
            raise WorkflowError("Single leave request cannot exceed 30 calendar days.")

        idem_key = state.get("idempotency_key") or compute_idempotency_key(
            emp_id, ltype, s_date, e_date
        )

        with get_session(settings) as session:
            # Duplicate / idempotency check (active or pending requests block resubmission)
            dup = session.scalar(
                select(LeaveRequest).where(
                    and_(
                        LeaveRequest.idempotency_key == idem_key,
                        LeaveRequest.status.in_(["pending_approval", "approved"]),
                    )
                )
            )
            if dup:
                raise WorkflowError(
                    f"Duplicate leave request prevented: active request {dup.request_code} "
                    f"already exists for {s_date} to {e_date}."
                )

            # If a previously cancelled/rejected record already holds idem_key, disambiguate so re-submission succeeds
            prev_inactive = session.scalar(
                select(LeaveRequest).where(LeaveRequest.idempotency_key == idem_key)
            )
            if prev_inactive:
                idem_key = f"{idem_key[:24]}-{uuid.uuid4().hex[:7]}"

            # Date overlap check
            overlap = session.scalar(
                select(LeaveRequest).where(
                    and_(
                        LeaveRequest.employee_id == emp_id,
                        LeaveRequest.status.in_(["pending_approval", "approved"]),
                        LeaveRequest.start_date <= e_date,
                        LeaveRequest.end_date >= s_date,
                    )
                )
            )
            if overlap:
                raise WorkflowError(
                    f"Overlapping leave request {overlap.request_code} exists "
                    f"({overlap.start_date} to {overlap.end_date})."
                )

            # Balance check
            bal = session.scalar(
                select(LeaveBalance).where(
                    and_(
                        LeaveBalance.employee_id == emp_id,
                        LeaveBalance.leave_type == ltype,
                        LeaveBalance.year == s_date.year,
                    )
                )
            )
            if not bal:
                # Try latest year balance fallback or create default if current year missing
                bal = session.scalar(
                    select(LeaveBalance).where(
                        and_(
                            LeaveBalance.employee_id == emp_id,
                            LeaveBalance.leave_type == ltype,
                        )
                    )
                )
            if bal:
                remaining = bal.allocated_days - bal.used_days
                if days > remaining:
                    raise WorkflowError(
                        f"Insufficient {ltype} leave balance: requested {days} day(s), "
                        f"remaining {remaining} day(s)."
                    )

            emp = session.get(Employee, emp_id)
            if not emp:
                raise WorkflowError(f"Employee ID {emp_id} not found.")

            req_code = f"LR-{s_date.year}-{uuid.uuid4().hex[:6].upper()}"
            lr = LeaveRequest(
                request_code=req_code,
                idempotency_key=idem_key,
                employee_id=emp_id,
                approver_employee_id=emp.manager_id,
                leave_type=ltype,
                start_date=s_date,
                end_date=e_date,
                days=days,
                reason=reason,
                status="pending_approval",
            )
            session.add(lr)
            session.flush()
            lr_id = lr.id
            approver_id = lr.approver_employee_id

        return {
            "days": days,
            "idempotency_key": idem_key,
            "request_code": req_code,
            "leave_request_id": lr_id,
            "approver_employee_id": approver_id,
            "status": "pending_approval",
        }

    def human_approval_gate(state: LeaveWorkflowState) -> Dict[str, Any]:
        # LangGraph human-in-the-loop interrupt: pauses until a human approves/rejects.
        decision_payload = interrupt(
            {
                "leave_request_id": state["leave_request_id"],
                "request_code": state["request_code"],
                "message": "Awaiting authorized manager or HR decision.",
            }
        )
        return {
            "decision": decision_payload["decision"],
            "decision_comment": decision_payload.get("comment", ""),
            "actor_user_id": decision_payload["actor_user_id"],
            "actor_role": decision_payload["actor_role"],
        }

    def finalize_decision(state: LeaveWorkflowState) -> Dict[str, Any]:
        decision = (state.get("decision") or "").lower()
        if decision not in {"approved", "rejected"}:
            raise WorkflowError(f"Invalid approval decision: {decision}")

        lr_id = int(state["leave_request_id"])
        with get_session(settings) as session:
            lr = session.get(LeaveRequest, lr_id)
            if not lr:
                raise WorkflowError(f"Leave request ID {lr_id} not found.")
            if lr.status != "pending_approval":
                raise WorkflowError(
                    f"Leave request {lr.request_code} is already '{lr.status}'."
                )

            lr.status = decision
            if decision == "approved":
                bal = session.scalar(
                    select(LeaveBalance).where(
                        and_(
                            LeaveBalance.employee_id == lr.employee_id,
                            LeaveBalance.leave_type == lr.leave_type,
                        )
                    )
                )
                if bal:
                    if bal.used_days + lr.days > bal.allocated_days:
                        raise WorkflowError("Leave balance would become negative on approval.")
                    bal.used_days += lr.days

            session.add(
                ApprovalRecord(
                    leave_request_id=lr.id,
                    actor_user_id=int(state["actor_user_id"]),
                    actor_role=str(state["actor_role"]),
                    decision=decision,
                    comment=str(state.get("decision_comment") or ""),
                )
            )
        return {"status": decision}

    builder = StateGraph(LeaveWorkflowState)
    builder.add_node("validate_and_create", validate_and_create)
    builder.add_node("human_approval_gate", human_approval_gate)
    builder.add_node("finalize_decision", finalize_decision)
    builder.add_edge(START, "validate_and_create")
    builder.add_edge("validate_and_create", "human_approval_gate")
    builder.add_edge("human_approval_gate", "finalize_decision")
    builder.add_edge("finalize_decision", END)
    return builder.compile(checkpointer=_CHECKPOINTER)


def submit_leave_request(
    user: UserContext,
    leave_type: str,
    start_date: date,
    end_date: date,
    reason: str,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Submit a new leave request and pause at human approval gate."""
    require_permission(user, "manage_own_leaves")
    if user.employee_id is None:
        raise WorkflowError("Current user is not linked to an employee profile.")

    graph = _build_leave_graph(settings)
    idem = compute_idempotency_key(user.employee_id, leave_type.strip().title(), start_date, end_date)
    attempt_thread_id = f"leave-{idem}-{uuid.uuid4().hex[:8]}"
    thread_config = {"configurable": {"thread_id": attempt_thread_id}}

    initial_state: LeaveWorkflowState = {
        "employee_id": user.employee_id,
        "leave_type": leave_type,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "reason": reason,
        "idempotency_key": idem,
    }
    result = graph.invoke(initial_state, config=thread_config)

    record_audit_event(
        action="leave_request_submitted",
        resource_type="leave_request",
        resource_id=str(result.get("request_code", "")),
        status="pending_approval",
        user=user,
        details={
            "leave_type": leave_type,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "days": result.get("days"),
        },
        settings=settings,
    )
    return result


def decide_leave_request(
    approver: UserContext,
    leave_request_id: int,
    decision: str,
    comment: str = "",
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Approve or reject a pending leave request as an authorized human approver."""
    require_permission(approver, "approve_team_leaves")
    clean_decision = decision.strip().lower()
    if clean_decision not in {"approved", "rejected"}:
        raise WorkflowError("Decision must be 'approved' or 'rejected'.")

    with get_session(settings) as session:
        lr = session.get(LeaveRequest, leave_request_id)
        if not lr:
            raise WorkflowError(f"Leave request {leave_request_id} not found.")
        if lr.status != "pending_approval":
            raise WorkflowError(f"Leave request {lr.request_code} is already '{lr.status}'.")
        if approver.employee_id is not None and lr.employee_id == approver.employee_id:
            raise AuthorizationError("Self-approval is prohibited: you cannot approve your own leave request.")

        # Manager scope check (HR/Admin can approve across departments; Managers only their department)
        if approver.role == "manager" and approver.department_id is not None:
            requester = session.get(Employee, lr.employee_id)
            if requester and requester.department_id != approver.department_id:
                raise AuthorizationError(
                    "Managers can only approve or reject leave requests within their own department."
                )

        idem = lr.idempotency_key
        req_code = lr.request_code

    # Resume LangGraph workflow only if this exact checkpoint thread is paused at human_approval_gate;
    # otherwise update DB transactionally (ensures restarts and unique attempt threads remain safe).
    graph = _build_leave_graph(settings)
    thread_config = {"configurable": {"thread_id": f"leave-{idem}"}}
    snapshot = graph.get_state(thread_config)
    if snapshot and snapshot.next == ("human_approval_gate",):
        graph.invoke(
            Command(
                resume={
                    "decision": clean_decision,
                    "comment": comment,
                    "actor_user_id": approver.user_id,
                    "actor_role": approver.role,
                }
            ),
            config=thread_config,
        )
    else:
        with get_session(settings) as session:
            lr = session.get(LeaveRequest, leave_request_id)
            if lr.status != "pending_approval":
                raise WorkflowError(f"Leave request {lr.request_code} is already '{lr.status}'.")
            lr.status = clean_decision
            if clean_decision == "approved":
                bal = session.scalar(
                    select(LeaveBalance).where(
                        and_(
                            LeaveBalance.employee_id == lr.employee_id,
                            LeaveBalance.leave_type == lr.leave_type,
                        )
                    )
                )
                if bal:
                    if bal.used_days + lr.days > bal.allocated_days:
                        raise WorkflowError("Insufficient leave balance at approval time.")
                    bal.used_days += lr.days
            session.add(
                ApprovalRecord(
                    leave_request_id=lr.id,
                    actor_user_id=approver.user_id,
                    actor_role=approver.role,
                    decision=clean_decision,
                    comment=comment,
                )
            )

    record_audit_event(
        action=f"leave_request_{clean_decision}",
        resource_type="leave_request",
        resource_id=req_code,
        status=clean_decision,
        user=approver,
        details={"comment": comment},
        settings=settings,
    )
    return {"request_code": req_code, "status": clean_decision}


def cancel_leave_request(
    user: UserContext,
    leave_request_id: int,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Allow an employee to cancel their own pending leave request."""
    require_permission(user, "manage_own_leaves")
    with get_session(settings) as session:
        lr = session.get(LeaveRequest, leave_request_id)
        if not lr:
            raise WorkflowError(f"Leave request {leave_request_id} not found.")
        if user.role == "employee" and lr.employee_id != user.employee_id:
            raise AuthorizationError("Employees can only cancel their own leave requests.")
        if lr.status != "pending_approval":
            raise WorkflowError(f"Only pending requests can be cancelled (current status: {lr.status}).")
        lr.status = "cancelled"
        req_code = lr.request_code
        session.add(
            ApprovalRecord(
                leave_request_id=lr.id,
                actor_user_id=user.user_id,
                actor_role=user.role,
                decision="cancelled",
                comment="Cancelled by requester",
            )
        )

    record_audit_event(
        action="leave_request_cancelled",
        resource_type="leave_request",
        resource_id=req_code,
        status="cancelled",
        user=user,
        settings=settings,
    )
    return {"request_code": req_code, "status": "cancelled"}


def list_leave_balances_for_user(
    user: UserContext,
    settings: Optional[Settings] = None,
) -> List[Dict[str, Any]]:
    """Return leave balances for the authenticated user's employee profile."""
    if user.employee_id is None:
        return []
    with get_session(settings) as session:
        rows = session.scalars(
            select(LeaveBalance).where(LeaveBalance.employee_id == user.employee_id)
        ).all()
        return [
            {
                "leave_type": b.leave_type,
                "year": b.year,
                "allocated_days": b.allocated_days,
                "used_days": b.used_days,
                "remaining_days": b.allocated_days - b.used_days,
            }
            for b in rows
        ]


def list_leave_requests_for_user(
    user: UserContext,
    pending_only: bool = False,
    for_approval_center: bool = False,
    settings: Optional[Settings] = None,
) -> List[Dict[str, Any]]:
    """Return leave requests scoped strictly by role and authorization."""
    with get_session(settings) as session:
        stmt = select(LeaveRequest, Employee).join(
            Employee, LeaveRequest.employee_id == Employee.id
        )
        if for_approval_center:
            require_permission(user, "approve_team_leaves")
            if user.role == "manager" and user.department_id is not None:
                stmt = stmt.where(Employee.department_id == user.department_id)
            if user.employee_id is not None:
                stmt = stmt.where(LeaveRequest.employee_id != user.employee_id)
        else:
            if user.role == "employee" or user.employee_id is not None and user.role not in {"hr", "administrator"}:
                if user.role == "employee":
                    stmt = stmt.where(LeaveRequest.employee_id == user.employee_id)
                elif user.role == "manager" and user.department_id is not None:
                    stmt = stmt.where(Employee.department_id == user.department_id)

        if pending_only:
            stmt = stmt.where(LeaveRequest.status == "pending_approval")

        stmt = stmt.order_by(LeaveRequest.created_at.desc())
        rows = session.execute(stmt).all()
        return [
            {
                "id": lr.id,
                "request_code": lr.request_code,
                "employee_id": lr.employee_id,
                "employee_name": emp.full_name,
                "department_id": emp.department_id,
                "leave_type": lr.leave_type,
                "start_date": lr.start_date.isoformat(),
                "end_date": lr.end_date.isoformat(),
                "days": lr.days,
                "reason": lr.reason,
                "status": lr.status,
                "created_at": lr.created_at.isoformat() if lr.created_at else "",
            }
            for lr, emp in rows
        ]
