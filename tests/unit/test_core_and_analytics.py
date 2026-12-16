"""Unit tests for configuration validation, log redaction, ETL cleaning, analytics, and PDF reports."""

from __future__ import annotations

from pathlib import Path

from app.analytics.metrics import get_executive_kpis, get_hr_analytics, get_project_analytics
from app.analytics.pdf_report import build_analytics_pdf_report
from app.core.config import BASE_DIR, Settings, validate_startup_config
from app.core.logging_utils import redact_secrets
from app.database.etl import clean_superstore_dataframe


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
