# Database Schema & Relational Design (`docs/DATABASE_SCHEMA.md`)

The relational database is defined in `app/database/models.py` using SQLAlchemy 2.1 ORM, supporting SQLite (`data/storage/copilot.db`) for local development and PostgreSQL via `DATABASE_URL` (`postgresql+psycopg2://...`).

---

## 1. Entity-Relationship Overview

```
departments (1) <--- (N) employees (1) <--- (N) leave_balances
     |                    |   ^                      
     |                    |   '--- self-FK manager_id
     v                    v
projects (1) <---> (N) employee_projects (N) <---> (1) employees
                          
employees (1) <--- (N) leave_requests (1) <--- (N) approval_records ---> (1) users
                                                                          |
users ---> employees, departments                                         v
audit_events (immutable log of actions across auth, SQL, RAG, workflows)

Independent analytical domain tables (from separate public benchmarks):
- sales_orders (9,994 cleaned Superstore rows)
- supply_chain_shipments (10,324 SCMS logistics rows)
- customer_tickets (8,469 Customer Support rows; PII emails excluded)
- document_records (tracks ChromaDB SHA-256 ingestion & RBAC metadata)
```

---

## 2. Core Tables & Constraints

1. **`departments`**: `id` (PK), `name` (unique, indexed), `cost_center`, `annual_budget`.
2. **`employees`**: `id` (PK), `employee_code` (unique), `full_name`, `department_id` (FK -> `departments.id`), `manager_id` (self-FK -> `employees.id`), `job_role`, `job_level`, `monthly_income` (blocked for Employee/Manager SQL queries), `overtime`, `attrition`, `performance_rating`, `work_life_balance`, `job_satisfaction`, `years_at_company`, `city`, `status`.
3. **`users`**: `id` (PK), `username` (unique), `display_name`, `password_hash` (`bcrypt`), `role` (`employee` | `manager` | `hr` | `administrator`), `employee_id` (FK), `department_id` (FK), `is_active`, `created_at`. **Never exposed to Database Agent.**
4. **`projects`**: `id` (PK), `project_code` (unique), `name`, `project_type`, `department_id` (FK), `manager_employee_id` (FK), `manager_name`, `status`, `overall_health`, `priority`, `start_date`, `planned_date`, `end_date`, `budget`, `expense`, `completion_pct`, `country`, `state`.
5. **`employee_projects`**: `id` (PK), `employee_id` (FK), `project_id` (FK), `role_in_project`, `allocation_pct`, `assigned_at`, `UNIQUE(employee_id, project_id)`.
6. **`leave_balances`**: `id` (PK), `employee_id` (FK), `leave_type` (`Casual` | `Sick` | `Earned`), `year`, `allocated_days`, `used_days`, `UNIQUE(employee_id, leave_type, year)`.
7. **`leave_requests`**: `id` (PK), `request_code` (unique), `idempotency_key` (unique), `employee_id` (FK), `approver_employee_id` (FK), `leave_type`, `start_date`, `end_date`, `days`, `reason`, `status`, `created_at`, `updated_at`.
8. **`approval_records`**: `id` (PK), `leave_request_id` (FK), `actor_user_id` (FK), `actor_role`, `decision`, `comment`, `decided_at`.
9. **`audit_events`**: `id` (PK), `actor_user_id`, `actor_username`, `actor_role`, `action`, `resource_type`, `resource_id`, `status`, `details_json`, `created_at`. **Never exposed to Database Agent.**
10. **`sales_orders`**, **`supply_chain_shipments`**, **`customer_tickets`**, **`document_records`**: Indexed analytical and document-registry tables.

---

## 3. Read-Only vs Controlled Write Separation

- **Analytical / Database Agent Queries (`app/database/session.py` -> `get_read_only_connection`):**
  - SQLite uses `file:<path>?mode=ro` (driver-level read-only).
  - PostgreSQL executes `SET TRANSACTION READ ONLY`.
  - Queries are AST-validated by `sqlglot` in `app/database/sql_guard.py` before execution.
- **Controlled Workflow Writes (`app/workflows/leave_workflow.py`, `app/auth/security.py`):**
  - Transactional SQLAlchemy sessions (`get_session`) with automatic rollback on error, foreign-key enforcement (`PRAGMA foreign_keys=ON`), idempotency keys, and audit event recording.
