"""Redesigned Enterprise Analytics & Reporting pages."""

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
from app.ui.theme import (
    ENTERPRISE_PALETTE,
    apply_chart_style,
    render_page_header,
    render_provenance_footer,
)


def render_executive_dashboard(user: UserContext, settings: Settings) -> None:
    require_permission(user, "view_dashboard")
    render_page_header(
        "Executive Operations Dashboard",
        "Cross-domain workforce, project portfolio, operations, and service metrics computed deterministically.",
        badge=f"Role Scope: {user.role.upper()}",
    )

    kpis = get_executive_kpis(user, settings)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Active Employees", f"{kpis['active_employees']:,}", f"Total Headcount: {kpis['total_employees']:,}")
    c2.metric("Workforce Attrition", f"{kpis['attrition_rate_pct']}%")
    c3.metric("Portfolio Projects", f"{kpis['total_projects']}", f"Needs Attention: {kpis['projects_needing_attention']}")
    c4.metric("Pending Leave Approvals", f"{kpis['pending_leave_approvals']}")

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Support Tickets", f"{kpis['total_tickets']:,}")
    c6.metric("Avg Rated CSAT", f"{kpis['avg_csat_score']} / 5.0" if kpis["avg_csat_score"] is not None else "N/A")
    if kpis["total_revenue"] is not None:
        c7.metric("Total Revenue", f"${kpis['total_revenue']:,.2f}")
        c8.metric("Net Profit", f"${kpis['total_profit']:,.2f}")
    else:
        c7.metric("Revenue Overview", "Restricted", "HR / Admin access")
        c8.metric("Net Profit Overview", "Restricted", "HR / Admin access")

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
                color_discrete_sequence=ENTERPRISE_PALETTE,
                text="project_count",
            )
            fig.update_traces(textposition="outside")
            apply_chart_style(fig, "Project Portfolio Health", "Health Status", "Projects")
            st.plotly_chart(fig, width="stretch")
        else:
            st.info("No project health records available.")
    with col_r:
        csat_data = get_customer_insights(user, settings=settings)
        if not csat_data["by_priority"].empty:
            fig2 = px.bar(
                csat_data["by_priority"],
                x="ticket_priority",
                y="tickets",
                color="avg_csat",
                color_continuous_scale=["#1E3A5F", "#0F766E"],
                text="tickets",
            )
            fig2.update_traces(textposition="outside")
            apply_chart_style(fig2, "Support Tickets & Avg CSAT by Priority", "Priority", "Tickets")
            st.plotly_chart(fig2, width="stretch")
        else:
            st.info("No customer support records available.")

    render_provenance_footer(
        "Data sources: IBM HR Analytics (1,470 synthetic records), Project Management (97 projects), "
        "Superstore Orders (9,994 cleaned rows), SCMS Logistics (10,324 shipments), Customer Support Tickets (8,469 rows)."
    )


def render_hr_analytics(user: UserContext, settings: Settings) -> None:
    render_page_header(
        "HR & Workforce Analytics",
        "Workforce distribution, attrition drivers, overtime correlation, and leave utilization.",
        badge=f"Scoped to: {user.role.upper()}",
    )

    scoped_base = get_hr_analytics(user, settings=settings)
    avail_depts = ["All"]
    if not scoped_base["by_department"].empty:
        avail_depts += sorted(scoped_base["by_department"]["department"].unique().tolist())

    dept_filter = st.selectbox("Department Filter", avail_depts)
    data = get_hr_analytics(user, department_filter=dept_filter, settings=settings)
    kpis = data["kpis"]
    if not kpis:
        st.info("No employee records match your authorization scope and selected filter.")
        return

    cols = st.columns(5)
    cols[0].metric("Headcount", f"{kpis['headcount']:,}")
    cols[1].metric("Attrition Rate", f"{kpis['attrition_rate_pct']}%")
    cols[2].metric("Overtime Rate", f"{kpis['overtime_pct']}%")
    cols[3].metric("Job Satisfaction", f"{kpis['avg_job_satisfaction']} / 4.0")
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
                color_continuous_scale=["#0F766E", "#1E3A5F"],
                text="headcount",
            )
            fig.update_traces(textposition="outside")
            apply_chart_style(fig, "Headcount & Attrition Rate (%) by Department", "Department", "Employees")
            st.plotly_chart(fig, width="stretch")
    with c2:
        if not data["by_overtime"].empty:
            fig2 = px.bar(
                data["by_overtime"],
                x="overtime_label",
                y="attrition_rate_pct",
                color="overtime_label",
                color_discrete_sequence=["#0F766E", "#1E3A5F"],
                text="attrition_rate_pct",
            )
            fig2.update_traces(texttemplate="%{text}%", textposition="outside")
            apply_chart_style(fig2, "Attrition Rate (%) by Overtime Status", "Overtime Group", "Attrition Rate (%)")
            st.plotly_chart(fig2, width="stretch")

    t1, t2 = st.tabs(["Department Breakdown", "Leave Summary"])
    with t1:
        st.dataframe(data["by_department"], width="stretch", hide_index=True)
    with t2:
        if data["leave_summary"].empty:
            st.info("No leave requests recorded within this scope.")
        else:
            st.dataframe(data["leave_summary"], width="stretch", hide_index=True)

    render_provenance_footer("Source: IBM HR Analytics (synthetic) + internal SQLite workforce & leave records.")


def render_project_analytics(user: UserContext, settings: Settings) -> None:
    render_page_header(
        "Project Management Analytics",
        "Portfolio progress, budget vs. actual expense utilization, and team workload allocation.",
    )

    c_f1, c_f2 = st.columns([1, 2])
    with c_f1:
        status_filter = st.selectbox(
            "Project Status",
            ["All", "In Progress", "Completed", "Planned", "On Hold", "Cancelled"],
        )
    with c_f2:
        search_term = st.text_input("Search Project Name or Manager", placeholder="Type to filter portfolio table...")

    data = get_project_analytics(user, status_filter=status_filter, settings=settings)
    kpis = data["kpis"]
    if not kpis:
        st.info("No projects match the selected status filter.")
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
            hole=0.45,
            color_discrete_sequence=ENTERPRISE_PALETTE,
        )
        apply_chart_style(fig, "Portfolio Distribution by Status", is_pie=True)
        st.plotly_chart(fig, width="stretch")
    with right:
        if not data["workload"].empty:
            top_wl = data["workload"].head(12).sort_values("total_allocation_pct", ascending=True)
            fig2 = px.bar(
                top_wl,
                x="total_allocation_pct",
                y="full_name",
                orientation="h",
                color="project_count",
                color_continuous_scale=["#0F766E", "#1E3A5F"],
            )
            apply_chart_style(fig2, "Top Resource Allocation Load (%)", "Allocation (%)", "Employee")
            st.plotly_chart(fig2, width="stretch")
        else:
            st.info("No resource allocations found for this status filter.")

    st.subheader("Project Portfolio Explorer")
    proj_df = data["projects"]
    if search_term.strip():
        mask = (
            proj_df["name"].str.contains(search_term, case=False, na=False)
            | proj_df["manager_name"].str.contains(search_term, case=False, na=False)
        )
        proj_df = proj_df[mask]

    if proj_df.empty:
        st.info("No projects match your search query.")
    else:
        page_size = 15
        total_pages = max(1, (len(proj_df) - 1) // page_size + 1)
        page_num = st.number_input("Page", min_value=1, max_value=total_pages, value=1, step=1)
        start_idx = (page_num - 1) * page_size
        st.caption(f"Showing {start_idx + 1}–{min(start_idx + page_size, len(proj_df))} of {len(proj_df)} projects")
        st.dataframe(proj_df.iloc[start_idx : start_idx + page_size], width="stretch", hide_index=True)

    render_provenance_footer("Source: Project Management Dashboard Dataset (97 simulated projects).")


def render_financial_analytics(user: UserContext, settings: Settings) -> None:
    try:
        require_permission(user, "view_financial_analytics")
    except AuthorizationError as exc:
        st.error(str(exc))
        return

    render_page_header(
        "Financial Performance Analytics",
        "Revenue, derived cost, net profit, and discount margin analysis.",
        badge="Restricted: HR & Administrator",
    )

    col_f1, col_f2, col_f3 = st.columns(3)
    with col_f1:
        start_dt = st.date_input("Start Date", value=date(2014, 1, 1))
    with col_f2:
        end_dt = st.date_input("End Date", value=date(2018, 12, 31))
    with col_f3:
        region = st.selectbox("Region", ["All", "West", "East", "Central", "South"])

    if start_dt > end_dt:
        st.warning("Start Date cannot be later than End Date.")
        return

    data = get_financial_analytics(
        user, start_date=start_dt, end_date=end_dt, region_filter=region, settings=settings
    )
    kpis = data["kpis"]
    if not kpis:
        st.info("No financial records found for the selected date range and region.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Revenue", f"${kpis['total_revenue']:,.2f}")
    c2.metric("Total Cost", f"${kpis['total_cost']:,.2f}")
    c3.metric("Net Profit", f"${kpis['total_profit']:,.2f}")
    c4.metric("Profit Margin", f"{kpis['profit_margin_pct']}%", f"Discount >20%: {kpis['high_discount_orders']:,}")

    fig_trend = px.line(
        data["monthly_trend"],
        x="order_month",
        y=["revenue", "cost", "profit"],
        color_discrete_sequence=ENTERPRISE_PALETTE,
    )
    apply_chart_style(fig_trend, "Monthly Revenue, Cost & Profit Trend", "Month", "Amount (USD)")
    st.plotly_chart(fig_trend, width="stretch")

    c_left, c_right = st.columns(2)
    with c_left:
        fig_reg = px.bar(
            data["by_region"],
            x="region",
            y="revenue",
            color="margin_pct",
            color_continuous_scale=["#1E3A5F", "#0F766E"],
            text_auto=".2s",
        )
        apply_chart_style(fig_reg, "Revenue & Margin (%) by Region", "Region", "Revenue (USD)")
        st.plotly_chart(fig_reg, width="stretch")
    with c_right:
        fig_cat = px.bar(
            data["by_category"],
            x="category",
            y="profit",
            color="avg_discount_pct",
            color_continuous_scale=["#0F766E", "#1E3A5F"],
            text_auto=".2s",
        )
        apply_chart_style(fig_cat, "Profit & Avg Discount (%) by Category", "Category", "Profit (USD)")
        st.plotly_chart(fig_cat, width="stretch")

    render_provenance_footer("Source: Sample Superstore Orders (9,994 cleaned rows; cost = sales - profit).")


def render_operations_analytics(user: UserContext, settings: Settings) -> None:
    require_permission(user, "view_ops_analytics")
    render_page_header(
        "Business Operations & Supply Chain Analytics",
        "Shipment mode performance, freight spend, and on-time delivery SLA adherence.",
    )

    mode = st.selectbox("Shipment Mode", ["All", "Air", "Truck", "Air Charter", "Ocean", "Unspecified"])
    data = get_operations_analytics(user, mode_filter=mode, settings=settings)
    kpis = data["kpis"]
    if not kpis:
        st.info("No shipment records match the selected mode.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Shipments", f"{kpis['total_shipments']:,}")
    c2.metric("Total Value (USD)", f"${kpis['total_shipment_value_usd']:,.2f}")
    c3.metric("On-Time Delivery", f"{kpis['on_time_delivery_pct']}%")
    c4.metric("Avg Delivery Delay", f"{kpis['avg_delay_days']} days")

    l, r = st.columns(2)
    with l:
        fig = px.bar(
            data["by_mode"],
            x="shipment_mode",
            y="shipments",
            color="avg_freight_usd",
            color_continuous_scale=["#0F766E", "#1E3A5F"],
            text="shipments",
        )
        fig.update_traces(textposition="outside")
        apply_chart_style(fig, "Shipments & Avg Freight Cost (USD) by Mode", "Shipment Mode", "Shipments")
        st.plotly_chart(fig, width="stretch")
    with r:
        top_c = data["top_countries"].sort_values("total_value", ascending=True)
        fig2 = px.bar(
            top_c,
            x="total_value",
            y="country",
            orientation="h",
            color_discrete_sequence=["#1E3A5F"],
        )
        apply_chart_style(fig2, "Top 12 Countries by Shipment Value (USD)", "Shipment Value (USD)", "Country")
        st.plotly_chart(fig2, width="stretch")

    render_provenance_footer("Source: USAID / SCMS Supply Chain Delivery Dataset (10,324 shipments).")


def render_customer_insights(user: UserContext, settings: Settings) -> None:
    require_permission(user, "view_ops_analytics")
    render_page_header(
        "Customer Support & CSAT Insights",
        "Ticket demand, resolution speed, and Customer Satisfaction ratings across priorities and channels.",
    )

    prio = st.selectbox("Ticket Priority", ["All", "Critical", "High", "Medium", "Low"])
    data = get_customer_insights(user, priority_filter=prio, settings=settings)
    kpis = data["kpis"]
    if not kpis:
        st.info("No support tickets match the selected priority.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Tickets", f"{kpis['total_tickets']:,}")
    c2.metric("Rated Tickets", f"{kpis['rated_tickets']:,}")
    c3.metric("Average CSAT", f"{kpis['avg_csat']} / 5.0" if kpis["avg_csat"] is not None else "N/A")
    c4.metric("Critical Tickets", f"{kpis['critical_tickets']:,}")

    l, r = st.columns(2)
    with l:
        fig = px.bar(
            data["by_priority"],
            x="ticket_priority",
            y="tickets",
            color="avg_csat",
            color_continuous_scale=["#1E3A5F", "#0F766E"],
            text="tickets",
        )
        fig.update_traces(textposition="outside")
        apply_chart_style(fig, "Ticket Volume & CSAT by Priority", "Priority", "Tickets")
        st.plotly_chart(fig, width="stretch")
    with r:
        fig2 = px.bar(
            data["by_channel"],
            x="ticket_channel",
            y="tickets",
            color="avg_csat",
            color_continuous_scale=["#1E3A5F", "#0F766E"],
            text="tickets",
        )
        fig2.update_traces(textposition="outside")
        apply_chart_style(fig2, "Ticket Volume & CSAT by Channel", "Channel", "Tickets")
        st.plotly_chart(fig2, width="stretch")

    st.subheader("Ticket Category Breakdown")
    st.dataframe(data["by_type"], width="stretch", hide_index=True)
    render_provenance_footer("Source: Customer Support Ticket Dataset (8,469 tickets; CSAT on 2,769 rated tickets).")


def render_report_center(user: UserContext, settings: Settings) -> None:
    try:
        require_permission(user, "generate_reports")
    except AuthorizationError as exc:
        st.error(str(exc))
        return

    render_page_header(
        "Automated Report Center",
        "Compile deterministic database KPIs and breakdown tables into downloadable PDF and CSV reports.",
    )

    available_reports = [
        "HR & Workforce Report",
        "Project Portfolio Report",
        "Supply Chain Operations Report",
        "Customer Insights Report",
    ]
    if user.has_permission("view_financial_analytics"):
        available_reports.append("Financial Performance Report")

    report_choice = st.selectbox("Report Domain", available_reports)

    dept_filter = "All"
    proj_status = "All"
    fin_region = "All"
    fin_start = date(2014, 1, 1)
    fin_end = date(2018, 12, 31)
    ops_mode = "All"
    csat_prio = "All"

    if report_choice == "HR & Workforce Report":
        hr_base = get_hr_analytics(user, settings=settings)
        dept_opts = ["All"] + (
            sorted(hr_base["by_department"]["department"].unique().tolist())
            if not hr_base["by_department"].empty
            else []
        )
        dept_filter = st.selectbox("Department Filter", dept_opts)
    elif report_choice == "Project Portfolio Report":
        proj_status = st.selectbox(
            "Project Status Filter",
            ["All", "In Progress", "Completed", "Planned", "On Hold", "Cancelled"],
        )
    elif report_choice == "Financial Performance Report":
        fc1, fc2, fc3 = st.columns(3)
        fin_start = fc1.date_input("Start Date", value=date(2014, 1, 1))
        fin_end = fc2.date_input("End Date", value=date(2018, 12, 31))
        fin_region = fc3.selectbox("Region", ["All", "West", "East", "Central", "South"])
    elif report_choice == "Supply Chain Operations Report":
        ops_mode = st.selectbox("Shipment Mode", ["All", "Air", "Truck", "Air Charter", "Ocean", "Unspecified"])
    else:
        csat_prio = st.selectbox("Ticket Priority", ["All", "Critical", "High", "Medium", "Low"])

    narrative = st.text_area(
        "Executive Note",
        value="Metrics above are deterministically computed from the verified Enterprise Operations database.",
    )

    if st.button("Generate PDF & CSV Report", type="primary"):
        if report_choice == "HR & Workforce Report":
            res = get_hr_analytics(user, department_filter=dept_filter, settings=settings)
            tables = {"Department Breakdown": res["by_department"], "Overtime Impact": res["by_overtime"]}
            csv_df = res["by_department"]
            f_summary = f"Role={user.role}, Department={dept_filter}"
        elif report_choice == "Project Portfolio Report":
            res = get_project_analytics(user, status_filter=proj_status, settings=settings)
            tables = {"Health Summary": res["by_health"], "Resource Workload": res["workload"].head(15)}
            csv_df = res["projects"]
            f_summary = f"Status={proj_status}"
        elif report_choice == "Financial Performance Report":
            if fin_start > fin_end:
                st.warning("Start Date cannot be later than End Date.")
                return
            res = get_financial_analytics(
                user, start_date=fin_start, end_date=fin_end, region_filter=fin_region, settings=settings
            )
            tables = {"Regional Performance": res["by_region"], "Category Performance": res["by_category"]}
            csv_df = res["by_region"]
            f_summary = f"Dates={fin_start}..{fin_end}, Region={fin_region}"
        elif report_choice == "Supply Chain Operations Report":
            res = get_operations_analytics(user, mode_filter=ops_mode, settings=settings)
            tables = {"Shipment Modes": res["by_mode"], "Top Countries": res["top_countries"]}
            csv_df = res["by_mode"]
            f_summary = f"Shipment Mode={ops_mode}"
        else:
            res = get_customer_insights(user, priority_filter=csat_prio, settings=settings)
            tables = {"By Priority": res["by_priority"], "By Channel": res["by_channel"]}
            csv_df = res["by_priority"]
            f_summary = f"Ticket Priority={csat_prio}"

        if not res["kpis"]:
            st.warning("No records matched the selected filters to build a report.")
            return

        pdf_bytes = build_analytics_pdf_report(
            title=report_choice,
            generated_by=user.display_name,
            role=user.role,
            filters_summary=f_summary,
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
            details={"filters": f_summary},
            settings=settings,
        )
        st.session_state["last_report_pdf"] = pdf_bytes
        st.session_state["last_report_csv"] = csv_df.to_csv(index=False).encode("utf-8")
        st.session_state["last_report_name"] = report_choice.lower().replace(" ", "_")
        st.success(f"Generated {report_choice} ({f_summary}).")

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
