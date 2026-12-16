"""Deterministic Pandas analytics across HR, Projects, Finance, Operations, and Customer Support.

All numerical metrics are computed deterministically in Python/Pandas — never by an LLM.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional

import pandas as pd
from sqlalchemy import select

from app.auth.security import UserContext, require_permission
from app.core.config import Settings
from app.database.models import (
    CustomerTicket,
    Department,
    Employee,
    EmployeeProject,
    LeaveRequest,
    Project,
    SalesOrder,
    SupplyChainShipment,
)
from app.database.session import get_session


def get_executive_kpis(user: UserContext, settings: Optional[Settings] = None) -> Dict[str, Any]:
    """Compute top-level cross-domain KPIs respecting the user's role."""
    require_permission(user, "view_dashboard")
    with get_session(settings) as session:
        emp_df = pd.read_sql(
            select(Employee.id, Employee.department_id, Employee.attrition, Employee.status),
            session.bind,
        )
        proj_df = pd.read_sql(
            select(Project.id, Project.status, Project.overall_health, Project.budget, Project.expense),
            session.bind,
        )
        leave_stmt = select(LeaveRequest.id, LeaveRequest.status, LeaveRequest.days)
        if not user.has_permission("view_all_hr_analytics"):
            if user.has_permission("view_team_hr_analytics") and user.department_id is not None:
                leave_stmt = leave_stmt.join(Employee, LeaveRequest.employee_id == Employee.id).where(
                    Employee.department_id == user.department_id
                )
            elif user.employee_id is not None:
                leave_stmt = leave_stmt.where(LeaveRequest.employee_id == user.employee_id)
        leave_df = pd.read_sql(leave_stmt, session.bind)
        sales_df = pd.read_sql(
            select(SalesOrder.sales, SalesOrder.profit),
            session.bind,
        )
        ticket_df = pd.read_sql(
            select(CustomerTicket.id, CustomerTicket.ticket_status, CustomerTicket.csat_score),
            session.bind,
        )

    active_emps = int((emp_df["status"] == "Active").sum()) if not emp_df.empty else 0
    total_emps = int(len(emp_df))
    attrition_pct = round(float(emp_df["attrition"].sum() / total_emps) * 100.0, 2) if total_emps else 0.0

    total_projects = int(len(proj_df))
    at_risk_projects = int((proj_df["overall_health"] == "Needs Attention").sum()) if not proj_df.empty else 0
    pending_leaves = int((leave_df["status"] == "pending_approval").sum()) if not leave_df.empty else 0

    total_revenue = round(float(sales_df["sales"].sum()), 2) if not sales_df.empty else 0.0
    total_profit = round(float(sales_df["profit"].sum()), 2) if not sales_df.empty else 0.0
    rated_csat = ticket_df["csat_score"].dropna() if not ticket_df.empty else pd.Series(dtype=float)
    avg_csat = round(float(rated_csat.mean()), 2) if not rated_csat.empty else None

    return {
        "total_employees": total_emps,
        "active_employees": active_emps,
        "attrition_rate_pct": attrition_pct,
        "total_projects": total_projects,
        "projects_needing_attention": at_risk_projects,
        "pending_leave_approvals": pending_leaves,
        "total_revenue": total_revenue if user.has_permission("view_financial_analytics") else None,
        "total_profit": total_profit if user.has_permission("view_financial_analytics") else None,
        "total_tickets": int(len(ticket_df)),
        "avg_csat_score": avg_csat,
    }


def get_hr_analytics(
    user: UserContext,
    department_filter: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Compute HR & workforce metrics scoped by RBAC (Employee/Manager/HR/Admin)."""
    with get_session(settings) as session:
        stmt = (
            select(
                Employee.id,
                Employee.department_id,
                Department.name.label("department"),
                Employee.job_role,
                Employee.monthly_income,
                Employee.overtime,
                Employee.attrition,
                Employee.performance_rating,
                Employee.work_life_balance,
                Employee.job_satisfaction,
                Employee.years_at_company,
                Employee.status,
            )
            .join(Department, Employee.department_id == Department.id)
        )
        if not user.has_permission("view_all_hr_analytics"):
            if user.has_permission("view_team_hr_analytics") and user.department_id is not None:
                stmt = stmt.where(Employee.department_id == user.department_id)
            elif user.employee_id is not None:
                stmt = stmt.where(Employee.id == user.employee_id)
        df = pd.read_sql(stmt, session.bind)

        leave_stmt = (
            select(
                LeaveRequest.leave_type,
                LeaveRequest.status,
                LeaveRequest.days,
                Employee.department_id,
                Department.name.label("department"),
            )
            .join(Employee, LeaveRequest.employee_id == Employee.id)
            .join(Department, Employee.department_id == Department.id)
        )
        if not user.has_permission("view_all_hr_analytics"):
            if user.has_permission("view_team_hr_analytics") and user.department_id is not None:
                leave_stmt = leave_stmt.where(Employee.department_id == user.department_id)
            elif user.employee_id is not None:
                leave_stmt = leave_stmt.where(LeaveRequest.employee_id == user.employee_id)
        leave_df = pd.read_sql(leave_stmt, session.bind)

    if department_filter and department_filter != "All":
        if not df.empty:
            df = df[df["department"] == department_filter]
        if not leave_df.empty:
            leave_df = leave_df[leave_df["department"] == department_filter]

    include_salary = user.has_permission("view_all_hr_analytics")
    if df.empty:
        return {"kpis": {}, "by_department": pd.DataFrame(), "by_overtime": pd.DataFrame(), "leave_summary": pd.DataFrame()}

    by_dept = (
        df.groupby("department", as_index=False)
        .agg(
            headcount=("id", "count"),
            attrition_count=("attrition", "sum"),
            overtime_count=("overtime", "sum"),
            avg_satisfaction=("job_satisfaction", "mean"),
            avg_tenure_years=("years_at_company", "mean"),
            avg_monthly_income=("monthly_income", "mean"),
        )
    )
    by_dept["attrition_rate_pct"] = ((by_dept["attrition_count"] / by_dept["headcount"]) * 100.0).round(2)
    by_dept["avg_satisfaction"] = by_dept["avg_satisfaction"].round(2)
    by_dept["avg_tenure_years"] = by_dept["avg_tenure_years"].round(2)
    if include_salary:
        by_dept["avg_monthly_income"] = by_dept["avg_monthly_income"].round(2)
    else:
        by_dept = by_dept.drop(columns=["avg_monthly_income"])

    by_overtime = (
        df.groupby("overtime", as_index=False)
        .agg(
            employees=("id", "count"),
            attrition_count=("attrition", "sum"),
            avg_work_life_balance=("work_life_balance", "mean"),
        )
    )
    by_overtime["attrition_rate_pct"] = ((by_overtime["attrition_count"] / by_overtime["employees"]) * 100.0).round(2)
    by_overtime["avg_work_life_balance"] = by_overtime["avg_work_life_balance"].round(2)
    by_overtime["overtime_label"] = by_overtime["overtime"].map({True: "OverTime: Yes", False: "OverTime: No"})

    leave_summary = (
        leave_df.groupby(["leave_type", "status"], as_index=False)
        .agg(request_count=("days", "count"), total_days=("days", "sum"))
        if not leave_df.empty
        else pd.DataFrame(columns=["leave_type", "status", "request_count", "total_days"])
    )

    kpis = {
        "headcount": int(len(df)),
        "attrition_rate_pct": round(float(df["attrition"].mean() * 100.0), 2),
        "overtime_pct": round(float(df["overtime"].mean() * 100.0), 2),
        "avg_job_satisfaction": round(float(df["job_satisfaction"].mean()), 2),
        "avg_monthly_income": round(float(df["monthly_income"].mean()), 2) if include_salary else None,
    }
    return {
        "kpis": kpis,
        "by_department": by_dept,
        "by_overtime": by_overtime,
        "leave_summary": leave_summary,
    }


def get_project_analytics(
    user: UserContext,
    status_filter: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Compute project portfolio health, budget variance, and resource workload."""
    require_permission(user, "view_dashboard")
    with get_session(settings) as session:
        proj_df = pd.read_sql(
            select(
                Project.id,
                Project.project_code,
                Project.name,
                Project.project_type,
                Department.name.label("department"),
                Project.manager_name,
                Project.status,
                Project.overall_health,
                Project.priority,
                Project.budget,
                Project.expense,
                Project.completion_pct,
                Project.start_date,
                Project.planned_date,
            ).join(Department, Project.department_id == Department.id),
            session.bind,
        )
        alloc_df = pd.read_sql(
            select(
                EmployeeProject.project_id,
                EmployeeProject.employee_id,
                Employee.full_name,
                EmployeeProject.allocation_pct,
            ).join(Employee, EmployeeProject.employee_id == Employee.id),
            session.bind,
        )

    if status_filter and status_filter != "All" and not proj_df.empty:
        proj_df = proj_df[proj_df["status"] == status_filter]
        if not alloc_df.empty:
            alloc_df = alloc_df[alloc_df["project_id"].isin(proj_df["id"])]

    if proj_df.empty:
        return {"kpis": {}, "by_health": pd.DataFrame(), "by_status": pd.DataFrame(), "workload": pd.DataFrame(), "projects": proj_df}

    proj_df["budget_utilization_pct"] = (
        (proj_df["expense"] / proj_df["budget"].replace(0, pd.NA)) * 100.0
    ).fillna(0.0).round(2)

    by_health = proj_df.groupby("overall_health", as_index=False).agg(
        project_count=("id", "count"),
        total_budget=("budget", "sum"),
        total_expense=("expense", "sum"),
        avg_completion_pct=("completion_pct", "mean"),
    )
    by_health["avg_completion_pct"] = by_health["avg_completion_pct"].round(1)

    by_status = proj_df.groupby("status", as_index=False).agg(
        project_count=("id", "count"),
        avg_completion_pct=("completion_pct", "mean"),
    )
    by_status["avg_completion_pct"] = by_status["avg_completion_pct"].round(1)

    workload = (
        alloc_df.groupby(["employee_id", "full_name"], as_index=False)
        .agg(project_count=("project_id", "count"), total_allocation_pct=("allocation_pct", "sum"))
        .sort_values("total_allocation_pct", ascending=False)
        if not alloc_df.empty
        else pd.DataFrame()
    )

    kpis = {
        "total_projects": int(len(proj_df)),
        "total_budget": round(float(proj_df["budget"].sum()), 2),
        "total_expense": round(float(proj_df["expense"].sum()), 2),
        "avg_completion_pct": round(float(proj_df["completion_pct"].mean()), 1),
        "needs_attention_count": int((proj_df["overall_health"] == "Needs Attention").sum()),
    }
    return {
        "kpis": kpis,
        "by_health": by_health,
        "by_status": by_status,
        "workload": workload,
        "projects": proj_df,
    }


def get_financial_analytics(
    user: UserContext,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    region_filter: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Compute revenue, cost, profit, and margin analytics (HR/Admin restricted)."""
    require_permission(user, "view_financial_analytics")
    with get_session(settings) as session:
        stmt = select(
            SalesOrder.order_date,
            SalesOrder.region,
            SalesOrder.segment,
            SalesOrder.category,
            SalesOrder.sub_category,
            SalesOrder.sales,
            SalesOrder.cost_amount,
            SalesOrder.profit,
            SalesOrder.discount,
            SalesOrder.quantity,
        )
        if start_date:
            stmt = stmt.where(SalesOrder.order_date >= start_date)
        if end_date:
            stmt = stmt.where(SalesOrder.order_date <= end_date)
        df = pd.read_sql(stmt, session.bind)

    if region_filter and region_filter != "All" and not df.empty:
        df = df[df["region"] == region_filter]

    if df.empty:
        return {"kpis": {}, "monthly_trend": pd.DataFrame(), "by_region": pd.DataFrame(), "by_category": pd.DataFrame()}

    df["order_month"] = pd.to_datetime(df["order_date"]).dt.to_period("M").astype(str)
    monthly_trend = (
        df.groupby("order_month", as_index=False)
        .agg(revenue=("sales", "sum"), cost=("cost_amount", "sum"), profit=("profit", "sum"))
        .sort_values("order_month")
    )

    by_region = df.groupby("region", as_index=False).agg(
        orders=("sales", "count"),
        revenue=("sales", "sum"),
        cost=("cost_amount", "sum"),
        profit=("profit", "sum"),
    )
    by_region["margin_pct"] = ((by_region["profit"] / by_region["revenue"].replace(0, pd.NA)) * 100.0).fillna(0.0).round(2)

    by_category = df.groupby("category", as_index=False).agg(
        revenue=("sales", "sum"),
        profit=("profit", "sum"),
        avg_discount=("discount", "mean"),
    )
    by_category["avg_discount_pct"] = (by_category["avg_discount"] * 100.0).round(2)

    total_rev = float(df["sales"].sum())
    total_profit = float(df["profit"].sum())
    kpis = {
        "order_line_items": int(len(df)),
        "total_revenue": round(total_rev, 2),
        "total_cost": round(float(df["cost_amount"].sum()), 2),
        "total_profit": round(total_profit, 2),
        "profit_margin_pct": round((total_profit / total_rev) * 100.0, 2) if total_rev else 0.0,
        "high_discount_orders": int((df["discount"] > 0.20).sum()),
    }
    return {
        "kpis": kpis,
        "monthly_trend": monthly_trend,
        "by_region": by_region,
        "by_category": by_category,
    }


def get_operations_analytics(
    user: UserContext,
    mode_filter: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Compute supply chain, shipment SLA delay, and freight cost analytics."""
    require_permission(user, "view_ops_analytics")
    with get_session(settings) as session:
        df = pd.read_sql(
            select(
                SupplyChainShipment.country,
                SupplyChainShipment.shipment_mode,
                SupplyChainShipment.product_group,
                SupplyChainShipment.line_item_quantity,
                SupplyChainShipment.line_item_value,
                SupplyChainShipment.weight_kg,
                SupplyChainShipment.freight_cost_usd,
                SupplyChainShipment.delivery_delay_days,
            ),
            session.bind,
        )

    if mode_filter and mode_filter != "All" and not df.empty:
        df = df[df["shipment_mode"] == mode_filter]

    if df.empty:
        return {"kpis": {}, "by_mode": pd.DataFrame(), "top_countries": pd.DataFrame()}

    by_mode = df.groupby("shipment_mode", as_index=False).agg(
        shipments=("line_item_value", "count"),
        total_value=("line_item_value", "sum"),
        avg_freight_usd=("freight_cost_usd", "mean"),
        avg_delay_days=("delivery_delay_days", "mean"),
    )
    by_mode["avg_freight_usd"] = by_mode["avg_freight_usd"].round(2)
    by_mode["avg_delay_days"] = by_mode["avg_delay_days"].round(2)

    top_countries = (
        df.groupby("country", as_index=False)
        .agg(shipments=("line_item_value", "count"), total_value=("line_item_value", "sum"))
        .sort_values("total_value", ascending=False)
        .head(12)
    )

    valid_delays = df["delivery_delay_days"].dropna()
    on_time_pct = round(float((valid_delays <= 0).mean() * 100.0), 2) if not valid_delays.empty else 0.0
    kpis = {
        "total_shipments": int(len(df)),
        "total_shipment_value_usd": round(float(df["line_item_value"].sum()), 2),
        "known_freight_spend_usd": round(float(df["freight_cost_usd"].dropna().sum()), 2),
        "on_time_delivery_pct": on_time_pct,
        "avg_delay_days": round(float(valid_delays.mean()), 2) if not valid_delays.empty else 0.0,
    }
    return {"kpis": kpis, "by_mode": by_mode, "top_countries": top_countries}


def get_customer_insights(
    user: UserContext,
    priority_filter: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Compute customer support ticket volume, SLA timing, and CSAT insights."""
    require_permission(user, "view_ops_analytics")
    with get_session(settings) as session:
        df = pd.read_sql(
            select(
                CustomerTicket.product_purchased,
                CustomerTicket.ticket_type,
                CustomerTicket.ticket_status,
                CustomerTicket.ticket_priority,
                CustomerTicket.ticket_channel,
                CustomerTicket.first_response_hours,
                CustomerTicket.resolution_hours,
                CustomerTicket.csat_score,
            ),
            session.bind,
        )

    if priority_filter and priority_filter != "All" and not df.empty:
        df = df[df["ticket_priority"] == priority_filter]

    if df.empty:
        return {"kpis": {}, "by_priority": pd.DataFrame(), "by_type": pd.DataFrame(), "by_channel": pd.DataFrame()}

    by_priority = df.groupby("ticket_priority", as_index=False).agg(
        tickets=("ticket_type", "count"),
        avg_csat=("csat_score", "mean"),
        avg_resolution_hours=("resolution_hours", "mean"),
    )
    by_priority["avg_csat"] = by_priority["avg_csat"].round(2)
    by_priority["avg_resolution_hours"] = by_priority["avg_resolution_hours"].round(2)

    by_type = df.groupby("ticket_type", as_index=False).agg(
        tickets=("ticket_priority", "count"),
        avg_csat=("csat_score", "mean"),
    )
    by_type["avg_csat"] = by_type["avg_csat"].round(2)

    by_channel = df.groupby("ticket_channel", as_index=False).agg(
        tickets=("ticket_priority", "count"),
        avg_csat=("csat_score", "mean"),
    )
    by_channel["avg_csat"] = by_channel["avg_csat"].round(2)

    rated = df["csat_score"].dropna()
    kpis = {
        "total_tickets": int(len(df)),
        "rated_tickets": int(len(rated)),
        "avg_csat": round(float(rated.mean()), 2) if not rated.empty else None,
        "critical_tickets": int((df["ticket_priority"] == "Critical").sum()),
        "closed_tickets": int((df["ticket_status"] == "Closed").sum()),
    }
    return {
        "kpis": kpis,
        "by_priority": by_priority,
        "by_type": by_type,
        "by_channel": by_channel,
    }
