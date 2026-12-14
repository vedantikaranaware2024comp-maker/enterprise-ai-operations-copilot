"""Reproducible ETL pipeline that cleans public/demo datasets and seeds the relational database."""

from __future__ import annotations

import os
import secrets
from datetime import date, datetime
from pathlib import Path
from typing import Dict, Optional

import bcrypt
import pandas as pd
from sqlalchemy import func, select

from app.core.config import BASE_DIR, Settings, get_settings
from app.core.logging_utils import get_logger
from app.database.models import (
    CustomerTicket,
    Department,
    Employee,
    EmployeeProject,
    LeaveBalance,
    LeaveRequest,
    Project,
    SalesOrder,
    SupplyChainShipment,
    User,
)
from app.database.session import get_session, init_db

logger = get_logger(__name__)

RAW_DIR = BASE_DIR / "data" / "raw"
SAMPLE_DIR = BASE_DIR / "data" / "sample"


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _parse_currency(val: object) -> float:
    if pd.isna(val):
        return 0.0
    cleaned = str(val).replace("$", "").replace(",", "").strip()
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return 0.0


def _parse_date(val: object, dayfirst: bool = False) -> Optional[date]:
    if pd.isna(val):
        return None
    ts = pd.to_datetime(str(val).strip(), dayfirst=dayfirst, format="mixed", errors="coerce")
    if pd.isna(ts):
        return None
    return ts.date()


def _parse_duration_hours(start_val: object, end_val: object) -> Optional[float]:
    if pd.isna(start_val) or pd.isna(end_val):
        return None
    t1 = pd.to_datetime(start_val, errors="coerce")
    t2 = pd.to_datetime(end_val, errors="coerce")
    if pd.isna(t1) or pd.isna(t2):
        return None
    hours = (t2 - t1).total_seconds() / 3600.0
    return round(hours, 2) if hours >= 0 else None


def clean_superstore_dataframe(csv_path: Path) -> pd.DataFrame:
    """Clean Superstore CSV by removing appended non-order sheets (806 invalid rows)."""
    df = pd.read_csv(csv_path, encoding="latin-1")
    df = df[df["Order Date"].notna() & df["Sales"].notna()].copy()
    df["row_id_num"] = pd.to_numeric(df["Row ID"], errors="coerce")
    df = df[df["row_id_num"].notna()].copy()
    df["order_date_parsed"] = pd.to_datetime(df["Order Date"], errors="coerce").dt.date
    df["ship_date_parsed"] = pd.to_datetime(df["Ship Date"], errors="coerce").dt.date
    df = df[df["order_date_parsed"].notna()].copy()
    df["sales"] = pd.to_numeric(df["Sales"], errors="coerce").fillna(0.0).round(2)
    df["profit"] = pd.to_numeric(df["Profit"], errors="coerce").fillna(0.0).round(2)
    df["discount"] = pd.to_numeric(df["Discount"], errors="coerce").fillna(0.0).round(4)
    df["quantity"] = pd.to_numeric(df["Quantity"], errors="coerce").fillna(1).astype(int)
    df["cost_amount"] = (df["sales"] - df["profit"]).round(2)
    return df


def seed_database(
    settings: Optional[Settings] = None,
    raw_dir: Optional[Path] = None,
    sample_dir: Optional[Path] = None,
    load_large_analytics: bool = True,
) -> Dict[str, int]:
    """Initialize schema and populate cleaned enterprise demonstration datasets.

    Idempotent: skips seeding if employees are already populated.
    """
    cfg = settings or get_settings()
    rdir = raw_dir or RAW_DIR
    sdir = sample_dir or SAMPLE_DIR
    init_db(cfg)

    counts: Dict[str, int] = {}
    with get_session(cfg) as session:
        existing_emp = session.scalar(select(func.count(Employee.id))) or 0
        if existing_emp > 0:
            counts["already_seeded"] = 1
            return counts

        # 1. Seed Departments
        dept_specs = [
            ("Research & Development", "CC-RD-100", 850000.0),
            ("Sales", "CC-SL-200", 620000.0),
            ("Human Resources", "CC-HR-300", 310000.0),
            ("Engineering & Operations", "CC-OP-400", 740000.0),
        ]
        dept_map: Dict[str, Department] = {}
        for dname, cc, budget in dept_specs:
            dept = Department(name=dname, cost_center=cc, annual_budget=budget)
            session.add(dept)
            dept_map[dname] = dept
        session.flush()

        # 2. Seed Employees from IBM HR Attrition dataset (1,470 rows) + clean named personas
        hr_path = rdir / "ibm_hr_attrition.csv"
        emp_by_dept: Dict[int, list[Employee]] = {d.id: [] for d in dept_map.values()}
        employees_created = 0

        if hr_path.exists():
            hr_df = pd.read_csv(hr_path)
            for idx, row in hr_df.iterrows():
                dname = str(row["Department"]).strip()
                dept = dept_map.get(dname, dept_map["Engineering & Operations"])
                emp_num = int(row["EmployeeNumber"])
                is_attrition = str(row["Attrition"]).strip().lower() == "yes"
                emp = Employee(
                    employee_code=f"EMP-{emp_num:04d}",
                    full_name=f"Employee {emp_num:04d}",
                    department_id=dept.id,
                    job_role=str(row["JobRole"]).strip(),
                    job_level=int(row["JobLevel"]),
                    monthly_income=float(row["MonthlyIncome"]),
                    overtime=str(row["OverTime"]).strip().lower() == "yes",
                    attrition=is_attrition,
                    performance_rating=int(row["PerformanceRating"]),
                    work_life_balance=int(row["WorkLifeBalance"]),
                    job_satisfaction=int(row["JobSatisfaction"]),
                    years_at_company=int(row["YearsAtCompany"]),
                    city=["Pune", "Bengaluru", "Mumbai", "Hyderabad"][idx % 4],
                    status="Exited" if is_attrition else "Active",
                )
                session.add(emp)
                emp_by_dept[dept.id].append(emp)
                employees_created += 1

        # Add the 4 named demo employees inspired by original repository CSVs
        session.flush()
        demo_manager = Employee(
            employee_code="EMP-9103",
            full_name="Raj Verma",
            department_id=dept_map["Engineering & Operations"].id,
            job_role="Engineering Manager",
            job_level=4,
            monthly_income=11500.0,
            overtime=False,
            attrition=False,
            performance_rating=4,
            work_life_balance=3,
            job_satisfaction=4,
            years_at_company=6,
            city="Pune",
            status="Active",
        )
        demo_hr = Employee(
            employee_code="EMP-9105",
            full_name="Priya Nair",
            department_id=dept_map["Human Resources"].id,
            job_role="HR Operations Specialist",
            job_level=3,
            monthly_income=8400.0,
            overtime=False,
            attrition=False,
            performance_rating=4,
            work_life_balance=4,
            job_satisfaction=4,
            years_at_company=5,
            city="Bengaluru",
            status="Active",
        )
        demo_admin = Employee(
            employee_code="EMP-9100",
            full_name="Ananya Deshmukh",
            department_id=dept_map["Engineering & Operations"].id,
            job_role="Platform Administrator",
            job_level=5,
            monthly_income=13200.0,
            overtime=False,
            attrition=False,
            performance_rating=4,
            work_life_balance=4,
            job_satisfaction=4,
            years_at_company=7,
            city="Pune",
            status="Active",
        )
        session.add_all([demo_manager, demo_hr, demo_admin])
        session.flush()

        demo_emp = Employee(
            employee_code="EMP-9101",
            full_name="Rahul Sharma",
            department_id=dept_map["Engineering & Operations"].id,
            manager_id=demo_manager.id,
            job_role="Software Engineer",
            job_level=2,
            monthly_income=6200.0,
            overtime=True,
            attrition=False,
            performance_rating=3,
            work_life_balance=3,
            job_satisfaction=4,
            years_at_company=3,
            city="Pune",
            status="Active",
        )
        demo_emp2 = Employee(
            employee_code="EMP-9102",
            full_name="Rima Patel",
            department_id=dept_map["Engineering & Operations"].id,
            manager_id=demo_manager.id,
            job_role="QA Automation Engineer",
            job_level=2,
            monthly_income=5800.0,
            overtime=False,
            attrition=False,
            performance_rating=4,
            work_life_balance=4,
            job_satisfaction=4,
            years_at_company=4,
            city="Bengaluru",
            status="Active",
        )
        demo_emp3 = Employee(
            employee_code="EMP-9104",
            full_name="Manasi Kulkarni",
            department_id=dept_map["Sales"].id,
            manager_id=demo_manager.id,
            job_role="Operations Analyst",
            job_level=3,
            monthly_income=7500.0,
            overtime=False,
            attrition=False,
            performance_rating=4,
            work_life_balance=3,
            job_satisfaction=4,
            years_at_company=4,
            city="Mumbai",
            status="Active",
        )
        session.add_all([demo_emp, demo_emp2, demo_emp3])
        session.flush()
        employees_created += 6
        counts["employees"] = employees_created

        # Assign managers to IBM employees cleanly
        for dept_id, dept_emps in emp_by_dept.items():
            for emp in dept_emps:
                emp.manager_id = demo_manager.id

        # 3. Seed Users (passwords read from env or generated securely — never hardcoded in source)
        admin_pw = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD")
        demo_pw = os.environ.get("BOOTSTRAP_DEMO_PASSWORD")
        generated_notes = []
        if not admin_pw:
            admin_pw = secrets.token_urlsafe(12)
            generated_notes.append(f"admin.ops (administrator): {admin_pw}")
        if not demo_pw:
            demo_pw = secrets.token_urlsafe(12)
            generated_notes.append(f"demo roles (employee/manager/hr): {demo_pw}")

        user_records = [
            User(
                username="rahul.sharma",
                display_name="Rahul Sharma",
                password_hash=hash_password(demo_pw),
                role="employee",
                employee_id=demo_emp.id,
                department_id=demo_emp.department_id,
            ),
            User(
                username="raj.verma",
                display_name="Raj Verma",
                password_hash=hash_password(demo_pw),
                role="manager",
                employee_id=demo_manager.id,
                department_id=demo_manager.department_id,
            ),
            User(
                username="priya.nair",
                display_name="Priya Nair",
                password_hash=hash_password(demo_pw),
                role="hr",
                employee_id=demo_hr.id,
                department_id=demo_hr.department_id,
            ),
            User(
                username="admin.ops",
                display_name="Ananya Deshmukh",
                password_hash=hash_password(admin_pw),
                role="administrator",
                employee_id=demo_admin.id,
                department_id=demo_admin.department_id,
            ),
        ]
        session.add_all(user_records)
        session.flush()
        counts["users"] = len(user_records)

        if generated_notes:
            cred_file = Path(cfg.log_dir) / "bootstrap_credentials.txt"
            cred_file.parent.mkdir(parents=True, exist_ok=True)
            cred_file.write_text(
                "One-time bootstrap demo credentials (gitignored; change after login):\n"
                + "\n".join(generated_notes)
                + "\n",
                encoding="utf-8",
            )

        # 4. Seed Leave Balances for active employees (2026)
        all_active = session.scalars(select(Employee).where(Employee.status == "Active")).all()
        balances = []
        for emp in all_active:
            for ltype, alloc in [("Casual", 12), ("Sick", 10), ("Earned", 15)]:
                used = 2 if (emp.id == demo_emp.id and ltype == "Casual") else 0
                balances.append(
                    LeaveBalance(
                        employee_id=emp.id,
                        leave_type=ltype,
                        year=2026,
                        allocated_days=alloc,
                        used_days=used,
                    )
                )
        session.add_all(balances)
        counts["leave_balances"] = len(balances)

        # 5. Seed initial Leave Requests aligned with cleaned sample data
        seed_leaves = [
            LeaveRequest(
                request_code="LR-2026-0001",
                idempotency_key="seed-lr-0001",
                employee_id=demo_emp.id,
                approver_employee_id=demo_manager.id,
                leave_type="Casual",
                start_date=date(2026, 2, 10),
                end_date=date(2026, 2, 11),
                days=2,
                reason="Family function in Pune",
                status="approved",
            ),
            LeaveRequest(
                request_code="LR-2026-0002",
                idempotency_key="seed-lr-0002",
                employee_id=demo_emp.id,
                approver_employee_id=demo_manager.id,
                leave_type="Sick",
                start_date=date(2026, 12, 21),
                end_date=date(2026, 12, 22),
                days=2,
                reason="Dental checkup and recovery",
                status="pending_approval",
            ),
            LeaveRequest(
                request_code="LR-2026-0003",
                idempotency_key="seed-lr-0003",
                employee_id=demo_emp2.id,
                approver_employee_id=demo_manager.id,
                leave_type="Earned",
                start_date=date(2026, 12, 28),
                end_date=date(2026, 12, 30),
                days=3,
                reason="Year-end planned vacation",
                status="pending_approval",
            ),
        ]
        session.add_all(seed_leaves)
        counts["leave_requests"] = len(seed_leaves)

        # 6. Seed Projects from project_management.csv (97 rows) + assignments
        pm_path = rdir / "project_management.csv"
        project_objs: list[Project] = []
        if pm_path.exists():
            pm_df = pd.read_csv(pm_path)
            dept_cycle = [
                dept_map["Engineering & Operations"].id,
                dept_map["Research & Development"].id,
                dept_map["Sales"].id,
            ]
            for idx, row in pm_df.iterrows():
                proj = Project(
                    project_code=f"PRJ-{int(row['Project ID']):03d}",
                    name=str(row["Project Name"]).strip(),
                    project_type=str(row["Project Type"]).strip(),
                    department_id=dept_cycle[idx % len(dept_cycle)],
                    manager_employee_id=demo_manager.id,
                    manager_name=str(row["Project Manager"]).strip(),
                    status=str(row["Status"]).strip(),
                    overall_health=str(row["Overall Project Health"]).strip(),
                    priority=str(row["Priority"]).strip(),
                    start_date=_parse_date(row["Start Date"], dayfirst=True),
                    planned_date=_parse_date(row["Planned Date"], dayfirst=True),
                    end_date=_parse_date(row["End Date"], dayfirst=True),
                    budget=_parse_currency(row["Budget"]),
                    expense=_parse_currency(row["Expense"]),
                    completion_pct=round(float(row["% Complete"]) * 100.0, 1),
                    country=str(row["Country (Geo)"]).strip(),
                    state=str(row["State"]).strip(),
                )
                project_objs.append(proj)
            session.add_all(project_objs)
            session.flush()
        counts["projects"] = len(project_objs)

        # Link active employees to projects cleanly
        assignments = []
        if project_objs:
            sample_pool = [demo_emp, demo_emp2, demo_emp3, demo_manager] + emp_by_dept[dept_map["Research & Development"].id][:30]
            for idx, proj in enumerate(project_objs):
                assigned_emp = sample_pool[idx % len(sample_pool)]
                assignments.append(
                    EmployeeProject(
                        employee_id=assigned_emp.id,
                        project_id=proj.id,
                        role_in_project="Developer" if idx % 2 == 0 else "Analyst",
                        allocation_pct=50 if idx % 3 == 0 else 80,
                    )
                )
            session.add_all(assignments)
        counts["employee_projects"] = len(assignments)

        if load_large_analytics:
            # 7. Seed Superstore Sales Orders (9,994 cleaned rows)
            ss_path = rdir / "superstore_sales.csv"
            if ss_path.exists():
                ss_df = clean_superstore_dataframe(ss_path)
                sales_objs = [
                    SalesOrder(
                        order_id=str(row["Order ID"]).strip(),
                        order_date=row["order_date_parsed"],
                        ship_date=row["ship_date_parsed"],
                        ship_mode=str(row["Ship Mode"]).strip(),
                        segment=str(row["Segment"]).strip(),
                        region=str(row["Region"]).strip(),
                        state=str(row["State"]).strip(),
                        city=str(row["City"]).strip(),
                        category=str(row["Category"]).strip(),
                        sub_category=str(row["Sub-Category"]).strip(),
                        product_name=str(row["Product Name"]).strip()[:200],
                        sales=float(row["sales"]),
                        quantity=int(row["quantity"]),
                        discount=float(row["discount"]),
                        profit=float(row["profit"]),
                        cost_amount=float(row["cost_amount"]),
                    )
                    for _, row in ss_df.iterrows()
                ]
                session.bulk_save_objects(sales_objs)
                counts["sales_orders"] = len(sales_objs)

            # 8. Seed SCMS Supply Chain Shipments (10,324 rows)
            scms_path = rdir / "scms_supply_chain.csv"
            if scms_path.exists():
                scms_df = pd.read_csv(scms_path)
                scms_objs = []
                for _, row in scms_df.iterrows():
                    sched = _parse_date(row["Scheduled Delivery Date"], dayfirst=True)
                    deliv = _parse_date(row["Delivered to Client Date"], dayfirst=True)
                    delay = (deliv - sched).days if (sched and deliv) else None
                    wt = pd.to_numeric(row["Weight (Kilograms)"], errors="coerce")
                    fr = pd.to_numeric(row["Freight Cost (USD)"], errors="coerce")
                    scms_objs.append(
                        SupplyChainShipment(
                            scms_id=int(row["ID"]),
                            project_code=str(row["Project Code"]).strip(),
                            country=str(row["Country"]).strip(),
                            managed_by=str(row["Managed By"]).strip(),
                            fulfill_via=str(row["Fulfill Via"]).strip(),
                            shipment_mode=str(row["Shipment Mode"]).strip() if pd.notna(row["Shipment Mode"]) else "Unspecified",
                            scheduled_delivery_date=sched,
                            delivered_date=deliv,
                            delivery_delay_days=delay,
                            product_group=str(row["Product Group"]).strip(),
                            sub_classification=str(row["Sub Classification"]).strip(),
                            vendor=str(row["Vendor"]).strip()[:120],
                            line_item_quantity=int(pd.to_numeric(row["Line Item Quantity"], errors="coerce") or 0),
                            line_item_value=float(pd.to_numeric(row["Line Item Value"], errors="coerce") or 0.0),
                            weight_kg=None if pd.isna(wt) else float(wt),
                            freight_cost_usd=None if pd.isna(fr) else float(fr),
                        )
                    )
                session.bulk_save_objects(scms_objs)
                counts["supply_chain_shipments"] = len(scms_objs)

            # 9. Seed Customer Support Tickets (8,469 rows; PII excluded)
            csat_path = rdir / "customer_support_tickets.csv"
            if csat_path.exists():
                csat_df = pd.read_csv(csat_path)
                ticket_objs = []
                for _, row in csat_df.iterrows():
                    csat_val = pd.to_numeric(row["Customer Satisfaction Rating"], errors="coerce")
                    first_resp = _parse_duration_hours(row["Date of Purchase"], row["First Response Time"])
                    res_hrs = _parse_duration_hours(row["First Response Time"], row["Time to Resolution"])
                    ticket_objs.append(
                        CustomerTicket(
                            ticket_id=int(row["Ticket ID"]),
                            product_purchased=str(row["Product Purchased"]).strip(),
                            purchase_date=_parse_date(row["Date of Purchase"], dayfirst=False),
                            ticket_type=str(row["Ticket Type"]).strip(),
                            ticket_subject=str(row["Ticket Subject"]).strip(),
                            ticket_status=str(row["Ticket Status"]).strip(),
                            ticket_priority=str(row["Ticket Priority"]).strip(),
                            ticket_channel=str(row["Ticket Channel"]).strip(),
                            first_response_hours=first_resp,
                            resolution_hours=res_hrs,
                            csat_score=None if pd.isna(csat_val) else float(csat_val),
                        )
                    )
                session.bulk_save_objects(ticket_objs)
                counts["customer_tickets"] = len(ticket_objs)

    return counts
