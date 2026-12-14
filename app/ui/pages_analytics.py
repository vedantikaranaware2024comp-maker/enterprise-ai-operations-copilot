"""Analytics & Reporting pages for the Enterprise AI Operations Copilot."""

from __future__ import annotations

from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

from app.analytics.metrics import (
    get_customer_insights,
    get_executive_kpis,
    get_financial_analytics,
    get_hr_analytics,
    get_operations_analytics,
    get_project_analytics,
)
from app.analytics.pdf_report import build_analytics_pdf_report
from app.auth.security import UserContext, record_audit_event, require_permission
from app.core.config import Settings
from app.core.exceptions import AuthorizationError


def render_executive_dashboard(user: UserContext, settings: Settings) -> None:
    require_permission(user, "view_dashboard")
    st.header("Executive Operations Dashboard")
    st.caption(
        "Live metrics aggregated deterministically from the relational SQLite/PostgreSQL database. "
        "Data provenance: IBM HR (synthetic), Project Management, Superstore (simulated), SCMS Supply Chain, and Customer Support datasets."
    )

    kpis = get_executive_kpis(user, settings)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Active Employees", f"{kpis['active_employees']:,}", f"Total: {kpis['total_employees']:,}")
    c2.metric("Attrition Rate", f"{kpis['attrition_rate_pct']}%")
    c3.metric("Projects Tracked", f"{kpis['total_projects']}", f"Needs Attention: {kpis['projects_needing_attention']}")
    c4.metric("Pending Leave Approvals", f"{kpis['pending_leave_approvals']}")

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Customer Tickets", f"{kpis['total_tickets']:,}")
    c6.metric("Avg CSAT (Rated)", f"{kpis['avg_csat_score']} / 5.0")
    if kpis["total_revenue"] is not None:
        c7.metric("Total Revenue", f"${kpis['total_revenue']:,.2f}")
        c8.metric("Total Profit", f"${kpis['total_profit']:,.2f}")
    else:
        c7.metric("Financial Revenue", "Restricted (HR/Admin)")
        c8.metric("Financial Profit", "Restricted (HR/Admin)")

    st.divider()
    col_l, col_r = st.columns(2)
    with col_l:
        proj_data = get_project_analytics(user, settings=settings)
        if not proj_data["by_health"].empty:
            fig = px.bar(
                proj_data["by_health"],
                x="overall_health",
                y="project_count",
                color="overall_health",
                title="Project Portfolio Health Distribution",
            )
            st.plotly_chart(fig, use_container_width=True)
    with col_r:
        csat_data = get_customer_insights(user, settings=settings)
        if not csat_data["by_priority"].empty:
            fig2 = px.bar(
                csat_data["by_priority"],
                x="ticket_priority",
                y="tickets",
                color="avg_csat",
                title="Support Ticket Volume & Avg CSAT by Priority",
            )
            st.plotly_chart(fig2, use_container_width=True)


def render_hr_analytics(user: UserContext, settings: Settings) -> None:
    st.header("HR & Workforce Analytics")
    st.caption(
        "Source: IBM HR Analytics (1,470 synthetic records) + internal demo workforce & leave records. "
        f"Scoped to role: `{user.role}`."
    )
    dept_filter = st.selectbox(
        "Filter by Department",
        ["All", "Research & Development", "Sales", "Human Resources", "Engineering & Operations"],
    )
    data = get_hr_analytics(user, department_filter=dept_filter, settings=settings)
    kpis = data["kpis"]
    if not kpis:
        st.info("No employee records available for your current scope and filter.")
        return

    cols = st.columns(5)
    cols[0].metric("Scoped Headcount", f"{kpis['headcount']:,}")
    cols[1].metric("Attrition Rate", f"{kpis['attrition_rate_pct']}%")
    cols[2].metric("Overtime Rate", f"{kpis['overtime_pct']}%")
    cols[3].metric("Avg Job Satisfaction", f"{kpis['avg_job_satisfaction']} / 4")
    cols[4].metric(
        "Avg Monthly Income",
        f"${kpis['avg_monthly_income']:,.2f}" if kpis["avg_monthly_income"] is not None else "Restricted",
    )

    c1, c2 = st.columns(2)
    with c1:
        if not data["by_department"].empty:
            fig = px.bar(
                data["by_department"],
                x="department",
                y="headcount",
                color="attrition_rate_pct",
                title="Headcount & Attrition Rate (%) by Department",
            )
            st.plotly_chart(fig, use_container_width=True)
    with c2:
        if not data["by_overtime"].empty:
            fig2 = px.bar(
                data["by_overtime"],
                x="overtime_label",
                y="attrition_rate_pct",
                color="overtime_label",
                title="Attrition Rate (%) by Overtime Status",
            )
            st.plotly_chart(fig2, use_container_width=True)

    st.subheader("Department Breakdown")
    st.dataframe(data["by_department"], use_container_width=True, hide_index=True)

    if not data["leave_summary"].empty:
        st.subheader("Leave Summary")
        st.dataframe(data["leave_summary"], use_container_width=True, hide_index=True)


def render_project_analytics(user: UserContext, settings: Settings) -> None:
    st.header("Project Management & Resource Allocation")
    st.caption("Source: Project Management Dashboard Dataset (97 projects) + employee project allocations.")

    status_filter = st.selectbox(
        "Filter by Project Status",
        ["All", "In Progress", "Completed", "Planned", "On Hold", "Cancelled"],
    )
    data = get_project_analytics(user, status_filter=status_filter, settings=settings)
    kpis = data["kpis"]
    if not kpis:
        st.info("No projects match the selected filter.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Projects", kpis["total_projects"])
    c2.metric("Total Budget", f"${kpis['total_budget']:,.2f}")
    c3.metric("Total Expense", f"${kpis['total_expense']:,.2f}")
    c4.metric("Avg Completion", f"{kpis['avg_completion_pct']}%")

    left, right = st.columns(2)
    with left:
        fig = px.pie(
            data["by_status"],
            names="status",
            values="project_count",
            title="Projects by Status",
        )
        st.plotly_chart(fig, use_container_width=True)
    with right:
        if not data["workload"].empty:
            fig2 = px.bar(
                data["workload"].head(12),
                x="full_name",
                y="total_allocation_pct",
                color="project_count",
                title="Top Resource Allocation Load (%)",
            )
            st.plotly_chart(fig2, use_container_width=True)

    st.subheader("Project Portfolio Explorer (Paginated)")
    proj_df = data["projects"]
    page_size = 15
    total_pages = max(1, (len(proj_df) - 1) // page_size + 1)
    page_num = st.number_input("Page", min_value=1, max_value=total_pages, value=1, step=1)
    start_idx = (page_num - 1) * page_size
    st.dataframe(
        proj_df.iloc[start_idx : start_idx + page_size],
        use_container_width=True,
        hide_index=True,
    )


def render_financial_analytics(user: UserContext, settings: Settings) -> None:
    try:
        require_permission(user, "view_financial_analytics")
    except AuthorizationError as exc:
        st.error(str(exc))
        return

    st.header("Financial Performance Analytics")
    st.caption("Source: Cleaned Superstore Orders (9,994 verified records; cost derived as Sales - Profit).")

    col_f1, col_f2, col_f3 = st.columns(3)
    with col_f1:
        start_dt = st.date_input("Start Date", value=date(2014, 1, 1))
    with col_f2:
        end_dt = st.date_input("End Date", value=date(2018, 12, 31))
    with col_f3:
        region = st.selectbox("Region", ["All", "West", "East", "Central", "South"])

    data = get_financial_analytics(
        user, start_date=start_dt, end_date=end_dt, region_filter=region, settings=settings
    )
    kpis = data["kpis"]
    if not kpis:
        st.warning("No financial records found in this date range/region.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Revenue", f"${kpis['total_revenue']:,.2f}")
    c2.metric("Cost / Expenses", f"${kpis['total_cost']:,.2f}")
    c3.metric("Net Profit", f"${kpis['total_profit']:,.2f}")
    c4.metric("Profit Margin", f"{kpis['profit_margin_pct']}%", f"High Discount (>20%): {kpis['high_discount_orders']}")

    fig_trend = px.line(
        data["monthly_trend"],
        x="order_month",
        y=["revenue", "cost", "profit"],
        title="Monthly Revenue, Cost & Profit Trend",
    )
    st.plotly_chart(fig_trend, use_container_width=True)

    c_left, c_right = st.columns(2)
    with c_left:
        fig_reg = px.bar(
            data["by_region"],
            x="region",
            y="revenue",
            color="margin_pct",
            title="Revenue & Margin % by Region",
        )
        st.plotly_chart(fig_reg, use_container_width=True)
    with c_right:
        fig_cat = px.bar(
            data["by_category"],
            x="category",
            y="profit",
            color="avg_discount_pct",
            title="Profit & Average Discount % by Category",
        )
        st.plotly_chart(fig_cat, use_container_width=True)


def render_operations_analytics(user: UserContext, settings: Settings) -> None:
    require_permission(user, "view_ops_analytics")
    st.header("Business Operations & Supply Chain Analytics")
    st.caption("Source: USAID / SCMS Supply Chain Delivery Dataset (10,324 shipments).")

    mode = st.selectbox("Shipment Mode Filter", ["All", "Air", "Truck", "Air Charter", "Ocean", "Unspecified"])
    data = get_operations_analytics(user, mode_filter=mode, settings=settings)
    kpis = data["kpis"]
    if not kpis:
        st.info("No shipment records match the selected mode.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Shipments", f"{kpis['total_shipments']:,}")
    c2.metric("Shipment Value", f"${kpis['total_shipment_value_usd']:,.2f}")
    c3.metric("On-Time Delivery", f"{kpis['on_time_delivery_pct']}%")
    c4.metric("Avg Delay (Days)", f"{kpis['avg_delay_days']}")

    l, r = st.columns(2)
    with l:
        fig = px.bar(
            data["by_mode"],
            x="shipment_mode",
            y="shipments",
            color="avg_freight_usd",
            title="Shipments & Avg Freight Cost (USD) by Mode",
        )
        st.plotly_chart(fig, use_container_width=True)
    with r:
        fig2 = px.bar(
            data["top_countries"],
            x="country",
            y="total_value",
            title="Top 12 Destination Countries by Shipment Value",
        )
        st.plotly_chart(fig2, use_container_width=True)


def render_customer_insights(user: UserContext, settings: Settings) -> None:
    require_permission(user, "view_ops_analytics")
    st.header("Customer Support & CSAT Insights")
    st.caption("Source: Customer Support Ticket Dataset (8,469 tickets; CSAT evaluated on 2,769 rated tickets).")

    prio = st.selectbox("Filter by Priority", ["All", "Critical", "High", "Medium", "Low"])
    data = get_customer_insights(user, priority_filter=prio, settings=settings)
    kpis = data["kpis"]
    if not kpis:
        st.info("No tickets match the selected priority.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Tickets", f"{kpis['total_tickets']:,}")
    c2.metric("Rated Tickets", f"{kpis['rated_tickets']:,}")
    c3.metric("Average CSAT", f"{kpis['avg_csat']} / 5.0")
    c4.metric("Critical Tickets", f"{kpis['critical_tickets']:,}")

    l, r = st.columns(2)
    with l:
        fig = px.bar(
            data["by_priority"],
            x="ticket_priority",
            y="tickets",
            color="avg_csat",
            title="Tickets & CSAT by Priority",
        )
        st.plotly_chart(fig, use_container_width=True)
    with r:
        fig2 = px.bar(
            data["by_channel"],
            x="ticket_channel",
            y="tickets",
            color="avg_csat",
            title="Tickets & CSAT by Channel",
        )
        st.plotly_chart(fig2, use_container_width=True)

    st.subheader("Ticket Category Breakdown")
    st.dataframe(data["by_type"], use_container_width=True, hide_index=True)


def render_report_center(user: UserContext, settings: Settings) -> None:
    try:
        require_permission(user, "generate_reports")
    except AuthorizationError as exc:
        st.error(str(exc))
        return

    st.header("Automated Report Generation (PDF & CSV)")
    st.caption("Generates deterministic ReportLab PDF and CSV reports with applied filters and timestamps.")

    available_reports = ["HR & Workforce Report", "Project Portfolio Report", "Supply Chain Operations Report", "Customer Insights Report"]
    if user.has_permission("view_financial_analytics"):
        available_reports.append("Financial Performance Report")

    report_choice = st.selectbox("Select Report Domain", available_reports)
    narrative = st.text_area(
        "Optional Executive Note",
        value="Metrics above are deterministically computed from the verified Enterprise Operations database.",
    )

    if st.button("Generate Report", type="primary"):
        if report_choice == "HR & Workforce Report":
            res = get_hr_analytics(user, settings=settings)
            tables = {"Department Breakdown": res["by_department"], "Overtime Impact": res["by_overtime"]}
            csv_df = res["by_department"]
        elif report_choice == "Project Portfolio Report":
            res = get_project_analytics(user, settings=settings)
            tables = {"Health Summary": res["by_health"], "Resource Workload": res["workload"].head(15)}
            csv_df = res["projects"]
        elif report_choice == "Financial Performance Report":
            res = get_financial_analytics(user, settings=settings)
            tables = {"Regional Performance": res["by_region"], "Category Performance": res["by_category"]}
            csv_df = res["by_region"]
        elif report_choice == "Supply Chain Operations Report":
            res = get_operations_analytics(user, settings=settings)
            tables = {"Shipment Modes": res["by_mode"], "Top Countries": res["top_countries"]}
            csv_df = res["by_mode"]
        else:
            res = get_customer_insights(user, settings=settings)
            tables = {"By Priority": res["by_priority"], "By Channel": res["by_channel"]}
            csv_df = res["by_priority"]

        pdf_bytes = build_analytics_pdf_report(
            title=report_choice,
            generated_by=user.display_name,
            role=user.role,
            filters_summary="Scope enforced by server-side RBAC",
            kpis=res["kpis"],
            tables=tables,
            narrative=narrative,
        )
        record_audit_event(
            action="report_generated",
            resource_type="report",
            resource_id=report_choice,
            status="success",
            user=user,
            settings=settings,
        )
        st.session_state["last_report_pdf"] = pdf_bytes
        st.session_state["last_report_csv"] = csv_df.to_csv(index=False).encode("utf-8")
        st.session_state["last_report_name"] = report_choice.lower().replace(" ", "_")

    if "last_report_pdf" in st.session_state:
        fname = st.session_state["last_report_name"]
        col1, col2 = st.columns(2)
        with col1:
            st.download_button(
                "Download PDF Report",
                data=st.session_state["last_report_pdf"],
                file_name=f"{fname}.pdf",
                mime="application/pdf",
            )
        with col2:
            st.download_button(
                "Download CSV Data",
                data=st.session_state["last_report_csv"],
                file_name=f"{fname}.csv",
                mime="text/csv",
            )
