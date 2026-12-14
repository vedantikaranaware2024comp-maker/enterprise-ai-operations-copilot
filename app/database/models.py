"""SQLAlchemy relational schema for the Enterprise AI Operations Copilot.

Compatible with both SQLite (local development) and PostgreSQL.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base class."""


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    cost_center: Mapped[str] = mapped_column(String(32), nullable=False)
    annual_budget: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    employees: Mapped[list["Employee"]] = relationship(back_populates="department")
    projects: Mapped[list["Project"]] = relationship(back_populates="department")


class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employee_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), nullable=False, index=True)
    manager_id: Mapped[Optional[int]] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    job_role: Mapped[str] = mapped_column(String(120), nullable=False)
    job_level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    monthly_income: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    overtime: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    attrition: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    performance_rating: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    work_life_balance: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    job_satisfaction: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    years_at_company: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    city: Mapped[str] = mapped_column(String(80), nullable=False, default="Pune")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Active", index=True)

    department: Mapped["Department"] = relationship(back_populates="employees")
    leave_balances: Mapped[list["LeaveBalance"]] = relationship(back_populates="employee")
    leave_requests: Mapped[list["LeaveRequest"]] = relationship(
        back_populates="employee",
        foreign_keys="LeaveRequest.employee_id",
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    employee_id: Mapped[Optional[int]] = mapped_column(ForeignKey("employees.id"), nullable=True)
    department_id: Mapped[Optional[int]] = mapped_column(ForeignKey("departments.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    project_type: Mapped[str] = mapped_column(String(120), nullable=False)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), nullable=False, index=True)
    manager_employee_id: Mapped[Optional[int]] = mapped_column(ForeignKey("employees.id"), nullable=True)
    manager_name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    overall_health: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    priority: Mapped[str] = mapped_column(String(40), nullable=False)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    planned_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    budget: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    expense: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    completion_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    country: Mapped[str] = mapped_column(String(80), nullable=False, default="USA")
    state: Mapped[str] = mapped_column(String(80), nullable=False, default="California")

    department: Mapped["Department"] = relationship(back_populates="projects")


class EmployeeProject(Base):
    __tablename__ = "employee_projects"
    __table_args__ = (
        UniqueConstraint("employee_id", "project_id", name="uq_employee_project"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    role_in_project: Mapped[str] = mapped_column(String(80), nullable=False)
    allocation_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    assigned_at: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)


class LeaveBalance(Base):
    __tablename__ = "leave_balances"
    __table_args__ = (
        UniqueConstraint("employee_id", "leave_type", "year", name="uq_leave_balance"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False, index=True)
    leave_type: Mapped[str] = mapped_column(String(32), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    allocated_days: Mapped[int] = mapped_column(Integer, nullable=False)
    used_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    employee: Mapped["Employee"] = relationship(back_populates="leave_balances")


class LeaveRequest(Base):
    __tablename__ = "leave_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False, index=True)
    approver_employee_id: Mapped[Optional[int]] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    leave_type: Mapped[str] = mapped_column(String(32), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    days: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_approval", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    employee: Mapped["Employee"] = relationship(
        back_populates="leave_requests",
        foreign_keys=[employee_id],
    )


class ApprovalRecord(Base):
    __tablename__ = "approval_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    leave_request_id: Mapped[int] = mapped_column(ForeignKey("leave_requests.id"), nullable=False, index=True)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    actor_username: Mapped[str] = mapped_column(String(80), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(60), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SalesOrder(Base):
    __tablename__ = "sales_orders"
    __table_args__ = (
        Index("ix_sales_order_date", "order_date"),
        Index("ix_sales_region_category", "region", "category"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    ship_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    ship_mode: Mapped[str] = mapped_column(String(40), nullable=False)
    segment: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    region: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(60), nullable=False)
    city: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    sub_category: Mapped[str] = mapped_column(String(60), nullable=False)
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    sales: Mapped[float] = mapped_column(Float, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    discount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    profit: Mapped[float] = mapped_column(Float, nullable=False)
    cost_amount: Mapped[float] = mapped_column(Float, nullable=False)


class SupplyChainShipment(Base):
    __tablename__ = "supply_chain_shipments"
    __table_args__ = (
        Index("ix_scms_country_mode", "country", "shipment_mode"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scms_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    project_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    country: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    managed_by: Mapped[str] = mapped_column(String(60), nullable=False)
    fulfill_via: Mapped[str] = mapped_column(String(60), nullable=False)
    shipment_mode: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    scheduled_delivery_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    delivered_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    delivery_delay_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    product_group: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    sub_classification: Mapped[str] = mapped_column(String(60), nullable=False)
    vendor: Mapped[str] = mapped_column(String(120), nullable=False)
    line_item_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    line_item_value: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    weight_kg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    freight_cost_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class CustomerTicket(Base):
    __tablename__ = "customer_tickets"
    __table_args__ = (
        Index("ix_ticket_type_priority", "ticket_type", "ticket_priority"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    product_purchased: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    purchase_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    ticket_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    ticket_subject: Mapped[str] = mapped_column(String(100), nullable=False)
    ticket_status: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    ticket_priority: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    ticket_channel: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    first_response_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    resolution_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    csat_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class DocumentRecord(Base):
    __tablename__ = "document_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_id: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    department: Mapped[str] = mapped_column(String(80), nullable=False)
    allowed_roles: Mapped[str] = mapped_column(String(160), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
