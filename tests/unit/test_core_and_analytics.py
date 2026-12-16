"""Unit tests for configuration validation, log redaction, ETL cleaning, analytics, and PDF reports."""

from __future__ import annotations

from pathlib import Path

from app.analytics.metrics import (
    get_customer_insights,
    get_executive_kpis,
    get_financial_analytics,
    get_hr_analytics,
    get_operations_analytics,
    get_project_analytics,
)
from app.analytics.pdf_report import build_analytics_pdf_report
from app.core.config import BASE_DIR, Settings, validate_startup_config
from app.core.logging_utils import redact_secrets
from app.database.etl import clean_superstore_dataframe


def test_dashboard_metrics_match_raw_sqlite_and_filters(isolated_settings, user_contexts) -> None:
    import sqlite3
    from datetime import date
    from app.database.models import CustomerTicket, SalesOrder, SupplyChainShipment
    from app.database.session import get_session

    admin = user_contexts["administrator"]
    with get_session(isolated_settings) as session:
        session.add_all([
            SalesOrder(
                order_id="ORD-1", order_date=date(2017, 5, 1), ship_date=date(2017, 5, 3),
                ship_mode="Standard Class", segment="Corporate", region="West",
                state="California", city="Los Angeles",
                category="Technology", sub_category="Phones", product_name="Phone A",
                sales=1200.0, cost_amount=900.0, profit=300.0, quantity=2, discount=0.1,
            ),
            SalesOrder(
                order_id="ORD-2", order_date=date(2017, 6, 1), ship_date=date(2017, 6, 4),
                ship_mode="Second Class", segment="Consumer", region="East",
                state="New York", city="New York",
                category="Furniture", sub_category="Chairs", product_name="Chair B",
                sales=800.0, cost_amount=650.0, profit=150.0, quantity=1, discount=0.25,
            ),
            SupplyChainShipment(
                scms_id=88001, project_code="PRJ-SCMS-1", country="India",
                managed_by="PMO - US", fulfill_via="Direct Drop", shipment_mode="Air",
                product_group="ARV", sub_classification="Adult", vendor="Vendor A",
                line_item_quantity=100, line_item_value=5000.0, freight_cost_usd=450.0, delivery_delay_days=-2,
            ),
            CustomerTicket(
                ticket_id=99001, product_purchased="Switch", ticket_type="Technical issue",
                ticket_subject="Network setup", ticket_status="Closed",
                ticket_priority="High", ticket_channel="Email", first_response_hours=1.5,
                resolution_hours=8.0, csat_score=4.0,
            ),
        ])

    db_path = isolated_settings.database_url.replace("sqlite:///", "")
    con = sqlite3.connect(db_path)

    exec_kpis = get_executive_kpis(admin, isolated_settings)
    emp_count, active_count = con.execute(
        "SELECT COUNT(*), SUM(CASE WHEN status='Active' THEN 1 ELSE 0 END) FROM employees"
    ).fetchone()
    proj_count, budget_sum, expense_sum = con.execute(
        "SELECT COUNT(*), ROUND(SUM(budget), 2), ROUND(SUM(expense), 2) FROM projects"
    ).fetchone()
    rev_sum, profit_sum = con.execute(
        "SELECT COALESCE(ROUND(SUM(sales), 2), 0.0), COALESCE(ROUND(SUM(profit), 2), 0.0) FROM sales_orders"
    ).fetchone()
    ticket_count, avg_csat = con.execute(
        "SELECT COUNT(*), ROUND(AVG(csat_score), 2) FROM customer_tickets"
    ).fetchone()

    assert exec_kpis["total_employees"] == emp_count
    assert exec_kpis["active_employees"] == active_count
    assert isinstance(exec_kpis["attrition_rate_pct"], float)
    assert exec_kpis["total_projects"] == proj_count
    assert exec_kpis["total_revenue"] == rev_sum
    assert exec_kpis["total_profit"] == profit_sum
    assert exec_kpis["total_tickets"] == ticket_count
    assert exec_kpis["avg_csat_score"] == avg_csat

    proj = get_project_analytics(admin, settings=isolated_settings)
    assert proj["kpis"]["total_budget"] == budget_sum
    assert proj["kpis"]["total_expense"] == expense_sum

    fin = get_financial_analytics(admin, settings=isolated_settings)
    assert fin["kpis"]["total_revenue"] == rev_sum
    assert fin["kpis"]["total_profit"] == profit_sum
    assert fin["kpis"]["high_discount_orders"] == 1

    ops = get_operations_analytics(admin, settings=isolated_settings)
    scms_count = con.execute("SELECT COUNT(*) FROM supply_chain_shipments").fetchone()[0]
    assert ops["kpis"]["total_shipments"] == scms_count
    assert ops["kpis"]["on_time_delivery_pct"] == 100.0

    csat = get_customer_insights(admin, settings=isolated_settings)
    assert csat["kpis"]["avg_csat"] == avg_csat

    # Filtering HR analytics by department must also scope leave_summary (not show other departments' leaves)
    sales_hr = get_hr_analytics(admin, department_filter="Sales", settings=isolated_settings)
    assert sales_hr["by_department"]["department"].tolist() == ["Sales"]
    sales_leave_days = con.execute(
        "SELECT COALESCE(SUM(l.days), 0) FROM leave_requests l "
        "JOIN employees e ON l.employee_id=e.id "
        "JOIN departments d ON e.department_id=d.id WHERE d.name='Sales'"
    ).fetchone()[0]
    got_leave_days = int(sales_hr["leave_summary"]["total_days"].sum()) if not sales_hr["leave_summary"].empty else 0
    assert got_leave_days == sales_leave_days
    con.close()


def test_config_detects_placeholder_groq_key(tmp_path: Path) -> None:
    cfg = Settings(
        GROQ_API_KEY="your_groq_api_key_here",
        LLM_PROVIDER="groq",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'a.db').as_posix()}",
        CHROMA_PERSIST_DIR=(tmp_path / "chroma").as_posix(),
        LOG_DIR=(tmp_path / "logs").as_posix(),
    )
    status = validate_startup_config(cfg, require_live_llm=True)
    assert not status.is_valid
    assert any("GROQ_API_KEY" in err for err in status.errors)


def test_log_redaction_masks_secrets() -> None:
    sample = "Error calling Groq with gsk_AbCdEf123456789 and password=mysecretpass"
    masked = redact_secrets(sample)
    assert "gsk_AbCdEf123456789" not in masked
    assert "mysecretpass" not in masked
    assert "***REDACTED***" in masked


def test_superstore_etl_removes_non_order_rows() -> None:
    raw_csv = BASE_DIR / "data" / "raw" / "superstore_sales.csv"
    cleaned = clean_superstore_dataframe(raw_csv)
    assert len(cleaned) == 9994
    assert cleaned["sales"].notna().all()
    assert cleaned["cost_amount"].notna().all()


def test_deterministic_hr_and_project_analytics(isolated_settings, user_contexts) -> None:
    hr_user = user_contexts["hr"]
    emp_user = user_contexts["employee"]

    hr_kpis_hr = get_hr_analytics(hr_user, settings=isolated_settings)["kpis"]
    hr_kpis_emp = get_hr_analytics(emp_user, settings=isolated_settings)["kpis"]
    assert hr_kpis_hr["headcount"] == 1476
    assert hr_kpis_hr["avg_monthly_income"] is not None
    assert hr_kpis_emp["headcount"] == 1
    assert hr_kpis_emp["avg_monthly_income"] is None

    proj = get_project_analytics(hr_user, settings=isolated_settings)
    assert proj["kpis"]["total_projects"] == 97

    exec_emp = get_executive_kpis(emp_user, settings=isolated_settings)
    assert exec_emp["total_revenue"] is None


def test_empty_analytics_filters_do_not_crash(isolated_settings, user_contexts) -> None:
    hr_user = user_contexts["hr"]
    empty_hr = get_hr_analytics(hr_user, department_filter="NonExistentDept", settings=isolated_settings)
    assert empty_hr["kpis"] == {}
    assert empty_hr["by_department"].empty

    empty_proj = get_project_analytics(hr_user, status_filter="NonExistentStatus", settings=isolated_settings)
    assert empty_proj["kpis"] == {}
    assert empty_proj["workload"].empty


def test_reportlab_pdf_generation(isolated_settings, user_contexts) -> None:
    hr_user = user_contexts["hr"]
    res = get_hr_analytics(hr_user, settings=isolated_settings)
    pdf_bytes = build_analytics_pdf_report(
        title="HR Analytics Test Report",
        generated_by=hr_user.display_name,
        role=hr_user.role,
        filters_summary="All Departments",
        kpis=res["kpis"],
        tables={"Department Summary": res["by_department"]},
    )
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 1000
