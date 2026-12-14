"""AST-validated, role-scoped, read-only SQL execution engine.

Replaces unsafe LLM-generated Python exec() calls with strict sqlglot AST
validation, table/column allowlists, read-only DB connections, row limits,
and execution timeouts.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import sqlglot
from sqlglot import exp
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthorizationError, SQLValidationError
from app.database.session import get_read_only_connection

# Allowlisted analytical tables and their permitted columns.
# Note: users, approval_records, and audit_events are intentionally excluded.
TABLE_ALLOWLIST: Dict[str, Set[str]] = {
    "departments": {"id", "name", "cost_center", "annual_budget"},
    "employees": {
        "id",
        "employee_code",
        "full_name",
        "department_id",
        "manager_id",
        "job_role",
        "job_level",
        "monthly_income",
        "overtime",
        "attrition",
        "performance_rating",
        "work_life_balance",
        "job_satisfaction",
        "years_at_company",
        "city",
        "status",
    },
    "projects": {
        "id",
        "project_code",
        "name",
        "project_type",
        "department_id",
        "manager_employee_id",
        "manager_name",
        "status",
        "overall_health",
        "priority",
        "start_date",
        "planned_date",
        "end_date",
        "budget",
        "expense",
        "completion_pct",
        "country",
        "state",
    },
    "employee_projects": {
        "id",
        "employee_id",
        "project_id",
        "role_in_project",
        "allocation_pct",
        "assigned_at",
    },
    "leave_balances": {
        "id",
        "employee_id",
        "leave_type",
        "year",
        "allocated_days",
        "used_days",
    },
    "leave_requests": {
        "id",
        "request_code",
        "employee_id",
        "approver_employee_id",
        "leave_type",
        "start_date",
        "end_date",
        "days",
        "reason",
        "status",
        "created_at",
    },
    "sales_orders": {
        "id",
        "order_id",
        "order_date",
        "ship_date",
        "ship_mode",
        "segment",
        "region",
        "state",
        "city",
        "category",
        "sub_category",
        "product_name",
        "sales",
        "quantity",
        "discount",
        "profit",
        "cost_amount",
    },
    "supply_chain_shipments": {
        "id",
        "scms_id",
        "project_code",
        "country",
        "managed_by",
        "fulfill_via",
        "shipment_mode",
        "scheduled_delivery_date",
        "delivered_date",
        "delivery_delay_days",
        "product_group",
        "sub_classification",
        "vendor",
        "line_item_quantity",
        "line_item_value",
        "weight_kg",
        "freight_cost_usd",
    },
    "customer_tickets": {
        "id",
        "ticket_id",
        "product_purchased",
        "purchase_date",
        "ticket_type",
        "ticket_subject",
        "ticket_status",
        "ticket_priority",
        "ticket_channel",
        "first_response_hours",
        "resolution_hours",
        "csat_score",
    },
}

ROLE_ALLOWED_TABLES: Dict[str, Set[str]] = {
    "employee": {
        "departments",
        "projects",
        "employee_projects",
        "leave_balances",
        "leave_requests",
        "sales_orders",
        "supply_chain_shipments",
        "customer_tickets",
    },
    "manager": {
        "departments",
        "employees",
        "projects",
        "employee_projects",
        "leave_balances",
        "leave_requests",
        "sales_orders",
        "supply_chain_shipments",
        "customer_tickets",
    },
    "hr": set(TABLE_ALLOWLIST.keys()),
    "administrator": set(TABLE_ALLOWLIST.keys()),
}

ROLE_BLOCKED_COLUMNS: Dict[str, Set[str]] = {
    "employee": {"monthly_income", "password_hash", "idempotency_key"},
    "manager": {"monthly_income", "password_hash", "idempotency_key"},
    "hr": {"password_hash", "idempotency_key"},
    "administrator": {"password_hash", "idempotency_key"},
}

DANGEROUS_NODE_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Command,
    exp.Commit,
    exp.Rollback,
    exp.Transaction,
    exp.Pragma,
    exp.Merge,
)

FORBIDDEN_SQL_FUNCTIONS = {
    "load_extension",
    "sqlite_compileoption_get",
    "randomblob",
    "zeroblob",
    "fts5",
    "edit",
}


@dataclass
class SQLQueryResult:
    """Validated SQL execution result."""

    validated_sql: str
    columns: List[str]
    rows: List[Dict[str, Any]]
    row_count: int
    execution_ms: float
    tables_accessed: List[str] = field(default_factory=list)


def strip_sql_fences(raw_sql: str) -> str:
    """Remove optional Markdown ```sql fences from LLM output."""
    cleaned = raw_sql.strip()
    cleaned = re.sub(r"^```(?:sql|sqlite)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def get_schema_description_for_role(role: str) -> str:
    """Return an allowlisted schema summary tailored to the caller's role."""
    role_key = role.lower()
    allowed_tables = sorted(ROLE_ALLOWED_TABLES.get(role_key, set()))
    blocked_cols = ROLE_BLOCKED_COLUMNS.get(role_key, set())
    lines = []
    for table in allowed_tables:
        cols = sorted(TABLE_ALLOWLIST[table] - blocked_cols)
        lines.append(f"- {table}({', '.join(cols)})")
    return "\n".join(lines)


def validate_and_scope_sql(
    raw_sql: str,
    role: str,
    employee_id: Optional[int] = None,
    department_id: Optional[int] = None,
    max_rows: int = 200,
) -> Tuple[str, List[str]]:
    """Parse, validate, role-restrict, and limit a SQL query using sqlglot AST."""
    cleaned = strip_sql_fences(raw_sql)
    if not cleaned:
        raise SQLValidationError("SQL query is empty.")

    role_key = (role or "").strip().lower()
    if role_key not in ROLE_ALLOWED_TABLES:
        raise AuthorizationError(f"Unsupported role '{role}' for SQL execution.")

    try:
        parsed_list = sqlglot.parse(cleaned, read="sqlite")
    except Exception as exc:
        raise SQLValidationError(f"Invalid SQL syntax: {exc}") from exc

    parsed_list = [node for node in parsed_list if node is not None]
    if len(parsed_list) != 1:
        raise SQLValidationError("Exactly one SQL statement is allowed per query.")

    tree = parsed_list[0]
    if not isinstance(tree, exp.Select):
        raise SQLValidationError("Only read-only SELECT queries are permitted.")

    for node in tree.walk():
        if isinstance(node, DANGEROUS_NODE_TYPES):
            raise SQLValidationError(
                f"Disallowed SQL operation detected: {type(node).__name__}"
            )
        if isinstance(node, exp.Anonymous) and node.name.lower() in FORBIDDEN_SQL_FUNCTIONS:
            raise SQLValidationError(f"Forbidden SQL function: {node.name}")
        if isinstance(node, exp.Func) and node.sql_name().lower() in FORBIDDEN_SQL_FUNCTIONS:
            raise SQLValidationError(f"Forbidden SQL function: {node.sql_name()}")

    # Collect CTE names so they are not flagged as unknown tables.
    cte_names: Set[str] = {
        cte.alias_or_name.lower()
        for cte in tree.find_all(exp.CTE)
        if cte.alias_or_name
    }

    referenced_tables: Set[str] = set()
    allowed_tables = ROLE_ALLOWED_TABLES[role_key]
    for tbl in tree.find_all(exp.Table):
        if tbl.db:
            raise SQLValidationError(
                f"Cross-database or system schema access ('{tbl.db}.{tbl.name}') is not allowed."
            )
        tname = tbl.name.lower()
        if tname in cte_names:
            continue
        if tname not in TABLE_ALLOWLIST:
            raise AuthorizationError(f"Access to table '{tname}' is forbidden.")
        if tname not in allowed_tables:
            raise AuthorizationError(
                f"Role '{role_key}' is not authorized to query table '{tname}'."
            )
        referenced_tables.add(tname)

    if not referenced_tables:
        raise SQLValidationError("Query must reference at least one authorized table.")

    blocked_cols = ROLE_BLOCKED_COLUMNS[role_key]
    all_allowed_cols = set().union(*(TABLE_ALLOWLIST[t] for t in referenced_tables))
    for col in tree.find_all(exp.Column):
        cname = col.name.lower()
        if cname == "*":
            if role_key in {"employee", "manager"} and "employees" in referenced_tables:
                raise AuthorizationError(
                    "Wildcard SELECT * on 'employees' is restricted for this role; select permitted columns explicitly."
                )
            continue
        if cname in blocked_cols:
            raise AuthorizationError(
                f"Column '{cname}' is restricted for role '{role_key}'."
            )
        if col.table:
            t_ref = col.table.lower()
            if t_ref in TABLE_ALLOWLIST and cname not in TABLE_ALLOWLIST[t_ref]:
                raise SQLValidationError(
                    f"Unknown column '{cname}' on table '{t_ref}'."
                )
        elif cname not in all_allowed_cols:
            # Allow SELECT aliases referenced in ORDER BY / GROUP BY.
            select_aliases = {
                s.alias.lower()
                for s in tree.find_all(exp.Alias)
                if s.alias
            }
            if cname not in select_aliases:
                raise SQLValidationError(
                    f"Column '{cname}' is not in the allowlisted columns for {sorted(referenced_tables)}."
                )

    # Row-level scoping for Employee and Manager roles on sensitive tables
    scoped_tables: Dict[str, str] = {}
    if role_key == "employee" and referenced_tables & {"leave_requests", "leave_balances"}:
        if employee_id is None:
            raise AuthorizationError(
                "Employee ID is required to query personal leave tables."
            )
        safe_emp_id = int(employee_id)
        for sensitive_tbl in ("leave_requests", "leave_balances"):
            if sensitive_tbl in referenced_tables:
                scoped_tables[sensitive_tbl] = (
                    f"(SELECT * FROM {sensitive_tbl} WHERE employee_id = {safe_emp_id})"
                )
    elif role_key == "manager" and referenced_tables & {"employees", "leave_requests", "leave_balances"}:
        if department_id is not None:
            safe_dept_id = int(department_id)
            if "employees" in referenced_tables:
                scoped_tables["employees"] = (
                    f"(SELECT * FROM employees WHERE department_id = {safe_dept_id})"
                )
            if "leave_requests" in referenced_tables:
                scoped_tables["leave_requests"] = (
                    f"(SELECT lr.* FROM leave_requests lr JOIN employees e ON lr.employee_id = e.id "
                    f"WHERE e.department_id = {safe_dept_id})"
                )
            if "leave_balances" in referenced_tables:
                scoped_tables["leave_balances"] = (
                    f"(SELECT lb.* FROM leave_balances lb JOIN employees e ON lb.employee_id = e.id "
                    f"WHERE e.department_id = {safe_dept_id})"
                )

    if scoped_tables:
        for tbl in list(tree.find_all(exp.Table)):
            tname = tbl.name.lower()
            if tname in scoped_tables:
                alias = tbl.alias or tname
                sub = sqlglot.parse_one(
                    f"{scoped_tables[tname]} AS {alias}",
                    read="sqlite",
                )
                tbl.replace(sub)

    # Enforce row limit ceiling
    existing_limit = tree.args.get("limit")
    if existing_limit is None:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
    else:
        try:
            lim_val = int(existing_limit.expression.name)
            if lim_val > max_rows or lim_val <= 0:
                tree.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
        except Exception:
            tree.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))

    final_sql = tree.sql(dialect="sqlite")
    return final_sql, sorted(referenced_tables)


def execute_safe_sql(
    raw_sql: str,
    role: str,
    employee_id: Optional[int] = None,
    department_id: Optional[int] = None,
    settings: Optional[Settings] = None,
) -> SQLQueryResult:
    """Validate and execute a read-only SQL query with timeout and row limits."""
    cfg = settings or get_settings()
    validated_sql, tables_accessed = validate_and_scope_sql(
        raw_sql=raw_sql,
        role=role,
        employee_id=employee_id,
        department_id=department_id,
        max_rows=cfg.sql_max_rows,
    )

    start = time.perf_counter()
    with get_read_only_connection(cfg) as (driver, conn):
        if driver == "sqlite":
            deadline = time.monotonic() + cfg.sql_query_timeout_seconds

            def _progress_check() -> int:
                return 1 if time.monotonic() > deadline else 0

            conn.set_progress_handler(_progress_check, 10000)
            try:
                cursor = conn.execute(validated_sql)
                fetched = cursor.fetchmany(cfg.sql_max_rows)
                columns = [desc[0] for desc in (cursor.description or [])]
                rows = [dict(zip(columns, row)) for row in fetched]
            except Exception as exc:
                raise SQLValidationError(f"Query execution failed: {exc}") from exc
            finally:
                conn.set_progress_handler(None, 0)
        else:
            try:
                res = conn.execute(text(validated_sql))
                columns = list(res.keys())
                rows = [dict(zip(columns, r)) for r in res.fetchmany(cfg.sql_max_rows)]
            except Exception as exc:
                raise SQLValidationError(f"Query execution failed: {exc}") from exc

    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
    return SQLQueryResult(
        validated_sql=validated_sql,
        columns=columns,
        rows=rows,
        row_count=len(rows),
        execution_ms=elapsed_ms,
        tables_accessed=tables_accessed,
    )
