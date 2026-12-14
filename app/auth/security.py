"""Password hashing, signed session tokens, and server-side RBAC."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Set

import bcrypt
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.database.models import AuditEvent, User
from app.database.session import get_session

VALID_ROLES = {"employee", "manager", "hr", "administrator"}

ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    "employee": {
        "view_dashboard",
        "use_assistant",
        "view_knowledge_base",
        "query_database",
        "view_ops_analytics",
        "manage_own_leaves",
    },
    "manager": {
        "view_dashboard",
        "use_assistant",
        "view_knowledge_base",
        "query_database",
        "view_ops_analytics",
        "view_project_analytics",
        "view_team_hr_analytics",
        "manage_own_leaves",
        "approve_team_leaves",
        "generate_reports",
    },
    "hr": {
        "view_dashboard",
        "use_assistant",
        "view_knowledge_base",
        "manage_documents",
        "query_database",
        "view_ops_analytics",
        "view_project_analytics",
        "view_team_hr_analytics",
        "view_all_hr_analytics",
        "view_financial_analytics",
        "manage_own_leaves",
        "approve_team_leaves",
        "generate_reports",
    },
    "administrator": {
        "view_dashboard",
        "use_assistant",
        "view_knowledge_base",
        "manage_documents",
        "query_database",
        "view_ops_analytics",
        "view_project_analytics",
        "view_team_hr_analytics",
        "view_all_hr_analytics",
        "view_financial_analytics",
        "manage_own_leaves",
        "approve_team_leaves",
        "generate_reports",
        "manage_users",
        "view_audit_logs",
        "view_evaluation",
    },
}


@dataclass(frozen=True)
class UserContext:
    """Authenticated server-side user identity and authorization context."""

    user_id: int
    username: str
    display_name: str
    role: str
    employee_id: Optional[int]
    department_id: Optional[int]

    def has_permission(self, permission: str) -> bool:
        return permission in ROLE_PERMISSIONS.get(self.role.lower(), set())


def hash_password(plain_password: str) -> str:
    """Hash a password using bcrypt."""
    if not plain_password or len(plain_password) < 6:
        raise ValueError("Password must be at least 6 characters long.")
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against its bcrypt hash."""
    if not plain_password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def require_permission(user: Optional[UserContext], permission: str) -> UserContext:
    """Server-side RBAC check; raises AuthorizationError if denied."""
    if user is None:
        raise AuthenticationError("Authentication is required for this operation.")
    if not user.has_permission(permission):
        raise AuthorizationError(
            f"Role '{user.role}' does not have permission '{permission}'."
        )
    return user


def record_audit_event(
    action: str,
    resource_type: str,
    resource_id: str = "",
    status: str = "success",
    user: Optional[UserContext] = None,
    actor_username: str = "anonymous",
    actor_role: str = "anonymous",
    details: Optional[Dict] = None,
    settings: Optional[Settings] = None,
) -> None:
    """Write a tamper-evident audit trail record (never logs secrets)."""
    safe_details = dict(details or {})
    for sensitive in ("password", "password_hash", "api_key", "token", "secret"):
        safe_details.pop(sensitive, None)

    with get_session(settings) as session:
        session.add(
            AuditEvent(
                actor_user_id=user.user_id if user else None,
                actor_username=user.username if user else actor_username,
                actor_role=user.role if user else actor_role,
                action=action,
                resource_type=resource_type,
                resource_id=str(resource_id),
                status=status,
                details_json=json.dumps(safe_details, default=str),
            )
        )


def authenticate_user(
    username: str,
    password: str,
    settings: Optional[Settings] = None,
) -> UserContext:
    """Authenticate username + password against hashed DB credentials."""
    clean_user = (username or "").strip().lower()
    if not clean_user or not password:
        raise AuthenticationError("Username and password are required.")

    with get_session(settings) as session:
        user = session.scalar(select(User).where(User.username == clean_user))
        if not user or not user.is_active or not verify_password(password, user.password_hash):
            record_audit_event(
                action="login_failed",
                resource_type="auth",
                resource_id=clean_user,
                status="denied",
                actor_username=clean_user,
                actor_role=user.role if user else "unknown",
                details={"reason": "invalid_credentials_or_inactive"},
                settings=settings,
            )
            raise AuthenticationError("Invalid username or password.")

        ctx = UserContext(
            user_id=user.id,
            username=user.username,
            display_name=user.display_name,
            role=user.role.lower(),
            employee_id=user.employee_id,
            department_id=user.department_id,
        )

    record_audit_event(
        action="login_success",
        resource_type="auth",
        resource_id=ctx.username,
        status="success",
        user=ctx,
        settings=settings,
    )
    return ctx


def create_session_token(
    user: UserContext,
    ttl_seconds: int = 28800,
    settings: Optional[Settings] = None,
) -> str:
    """Create an HMAC-SHA256 signed session token."""
    cfg = settings or get_settings()
    payload = {
        "uid": user.user_id,
        "usr": user.username,
        "name": user.display_name,
        "role": user.role,
        "emp": user.employee_id,
        "dept": user.department_id,
        "exp": int(time.time()) + ttl_seconds,
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    sig = hmac.new(cfg.session_secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_session_token(token: str, settings: Optional[Settings] = None) -> UserContext:
    """Validate signature and expiry of a session token."""
    cfg = settings or get_settings()
    if not token or "." not in token:
        raise AuthenticationError("Invalid session token.")
    raw, sig = token.rsplit(".", 1)
    expected = hmac.new(cfg.session_secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise AuthenticationError("Session token signature verification failed.")
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
    except Exception as exc:
        raise AuthenticationError("Malformed session token.") from exc

    if int(payload.get("exp", 0)) < int(time.time()):
        raise AuthenticationError("Session token has expired.")

    return UserContext(
        user_id=int(payload["uid"]),
        username=str(payload["usr"]),
        display_name=str(payload["name"]),
        role=str(payload["role"]),
        employee_id=payload.get("emp"),
        department_id=payload.get("dept"),
    )


def list_users(actor: UserContext, settings: Optional[Settings] = None) -> List[Dict]:
    """Admin-only user directory listing (excludes password hashes)."""
    require_permission(actor, "manage_users")
    with get_session(settings) as session:
        rows = session.scalars(select(User).order_by(User.id)).all()
        return [
            {
                "id": u.id,
                "username": u.username,
                "display_name": u.display_name,
                "role": u.role,
                "employee_id": u.employee_id,
                "department_id": u.department_id,
                "is_active": u.is_active,
                "created_at": u.created_at.isoformat() if u.created_at else "",
            }
            for u in rows
        ]


def create_user_account(
    actor: UserContext,
    username: str,
    display_name: str,
    password: str,
    role: str,
    employee_id: Optional[int] = None,
    department_id: Optional[int] = None,
    settings: Optional[Settings] = None,
) -> int:
    """Admin-only user creation."""
    require_permission(actor, "manage_users")
    role_clean = role.strip().lower()
    if role_clean not in VALID_ROLES:
        raise ValueError(f"Invalid role '{role}'. Must be one of {sorted(VALID_ROLES)}.")

    uname = username.strip().lower()
    with get_session(settings) as session:
        existing = session.scalar(select(User).where(User.username == uname))
        if existing:
            raise ValueError(f"Username '{uname}' already exists.")
        new_user = User(
            username=uname,
            display_name=display_name.strip(),
            password_hash=hash_password(password),
            role=role_clean,
            employee_id=employee_id,
            department_id=department_id,
            is_active=True,
        )
        session.add(new_user)
        session.flush()
        new_id = new_user.id

    record_audit_event(
        action="user_created",
        resource_type="user",
        resource_id=str(new_id),
        status="success",
        user=actor,
        details={"created_username": uname, "role": role_clean},
        settings=settings,
    )
    return new_id


def update_user_role_or_status(
    actor: UserContext,
    target_user_id: int,
    new_role: Optional[str] = None,
    is_active: Optional[bool] = None,
    settings: Optional[Settings] = None,
) -> None:
    """Admin-only role/status update."""
    require_permission(actor, "manage_users")
    with get_session(settings) as session:
        target = session.get(User, target_user_id)
        if not target:
            raise ValueError(f"User ID {target_user_id} not found.")
        if new_role is not None:
            r_clean = new_role.strip().lower()
            if r_clean not in VALID_ROLES:
                raise ValueError(f"Invalid role '{new_role}'.")
            target.role = r_clean
        if is_active is not None:
            target.is_active = bool(is_active)

    record_audit_event(
        action="user_updated",
        resource_type="user",
        resource_id=str(target_user_id),
        status="success",
        user=actor,
        details={"new_role": new_role, "is_active": is_active},
        settings=settings,
    )
