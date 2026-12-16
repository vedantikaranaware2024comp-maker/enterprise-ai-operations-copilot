# Development Log (`docs/DEVELOPMENT_LOG.md`)

Chronological engineering log recording real milestones, observed bugs, and fixes.

---

## 2026-12-14 — Initial Git Upload & Phase 0 Audit
- Audited all 13 Python scripts, 4 Jupyter notebooks, legacy prototype PDF, and original demo CSVs (`employee_details.csv`, `employee_leaves.csv`, `employee_projects.csv`).
- Identified and removed a hardcoded Groq API key from 5 files prior to initial GitHub commit `9aefce0` (`git log -p --all` verified 0 secrets in history).
- Created Phase 0 architecture and audit documentation (`PROJECT_AUDIT.md`, `EXISTING_ISSUES.md`, `ARCHITECTURE.md`, `TECH_STACK.md`, `DEVELOPMENT_ROADMAP.md`).

## 2026-12-14 — Phase 1–2: Restructuring, Public Dataset ETL & Configuration
- Archived obsolete learning scripts and notebooks cleanly under `archive/prototypes/` and `archive/notebooks/`.
- Installed missing engineering dependencies (`SQLAlchemy`, `sqlglot`, `plotly`, `pytest`, `locust`, `openpyxl`) in Python 3.12 (`mmcoe_env`) and locked `requirements.txt`.
- Downloaded and inspected 5 public datasets + OpenGov CC0 HR manual (`data/raw/`), uncovering and fixing 806 non-order sheet rows in `superstore_sales.csv` and mixed date/currency formatting in `project_management.csv`.
- Built `app/core/config.py`, `app/core/logging_utils.py` (secret redaction), and `app/services/llm.py` (Groq + LocalFallback + MockLLM abstraction).

## 2026-12-14 — Phase 3–8: Database, Persistent RAG, LangGraph, Analytics, Workflows, RBAC & UI
- Implemented normalized SQLAlchemy schema (`app/database/models.py`), read-only connection wrapper (`app/database/session.py`), and `sqlglot` AST SQL validator (`app/database/sql_guard.py`).
- Seeded 34,000+ relational & analytical records via `scripts/seed_db.py` (`employees=1476`, `projects=97`, `sales_orders=9994`, `supply_chain_shipments=10324`, `customer_tickets=8469`).
- Built `PersistentRAGPipeline` (`app/rag/pipeline.py`) with SHA-256 deduplication and ChromaDB role boolean metadata filtering; verified 167 chunks ingested with 0 duplicates on re-run and blocked confidential HR doc retrieval for `employee` role.
- Implemented deterministic Pandas analytics (`app/analytics/metrics.py`), ReportLab PDF generator (`app/analytics/pdf_report.py`), `bcrypt` + HMAC auth/RBAC (`app/auth/security.py`), LangGraph leave workflow (`app/workflows/leave_workflow.py`), 6-agent orchestrator (`app/agents/copilot_graph.py`), and all 16 UI modules (`app/ui/`, `main.py`).

## 2026-12-14 — Phase 9–11: Testing, Calibration, Evaluation & Benchmarking
- Ran initial 25-case Pytest suite: **22 passed, 3 failed**. Root-caused and fixed:
  1. LangGraph checkpoint `thread_id` collision on duplicate submission retries in `leave_workflow.py` (fixed using unique per-attempt `thread_id` and strict `snapshot.next == ("human_approval_gate",)` resume check).
  2. RAG unanswerable false-positive match at distance `0.73` (measured actual ChromaDB distances across 50 RAG cases: answerable max `0.6512`, unanswerable min `0.6183`, calibrated hybrid semantic `max_distance=0.68` + borderline content-token overlap check).
  3. Relative `AppTest.from_file("main.py")` path resolution in `tests/integration/test_agents_and_workflows.py`.
- Re-ran Pytest suite: **25/25 passed**.
- Executed 200-case evaluation suite (`evaluation/runner.py`) and Locust load benchmark (`scripts/locustfile.py`).

## 2026-12-15 — Phase 1: Groq Integration Repair & LLM Reliability Audit
- Replaced deprecated `llama-3.3-70b-versatile` default with Groq-verified `openai/gpt-oss-120b` in `app/core/config.py`, `.env.example`, and documentation (without touching user's `.env`).
- Added HTTP error classification in `app/services/llm.py` (`classify_groq_error`): non-retryable `400/401/403/404/422` errors fail immediately with sanitized messages; transient `408/429/5xx` errors retry with exponential backoff + jitter.
- Enforced strict `LLM_PROVIDER=groq` mode (never silently falls back) and added `get_provider_diagnostics()` + explicit fallback disclosure banners in Streamlit UI (`app/ui/pages_operations.py`, `app/ui/pages_admin.py`).
- Fixed two schema mismatches in `LocalFallbackLLMClient._sql_fallback()` (`customer_tickets` columns `ticket_type`/`ticket_priority`, `supply_chain_shipments` instead of nonexistent `operations_inventory`, plus role-safe `projects` default).
- Audited and tightened Supervisor, RAG, Database, and Verification prompts and expanded prompt-injection detection (`SEC-013`).
- Added mocked Groq error/retry tests, fallback SQL schema tests (`tests/unit/test_groq_and_fallback_sql.py`), authenticated Streamlit `AppTest` flow, and optional live Groq smoke test (`scripts/live_groq_smoke_test.py`, `tests/integration/test_live_groq_smoke.py`).

## 2026-12-16 — Phase 2–8 Audit, Bug Fixes & Enterprise UI/UX Redesign
- **Dataset & KB Cleanup:** Safely purged 114 legacy prototype chunks from ChromaDB + `document_records`, archived legacy reference PDF and `data/sample/*.csv` into `archive/`, removed unused `SAMPLE_DIR` in `etl.py`, and cleaned 32 leftover evaluation leave rows from `copilot.db`.
- **Verification & RAG Fixes:** Fixed `verification_node()` in `app/agents/copilot_graph.py` so DB, Analytics, RAG, and Workflow errors set `verification_passed = False` and reject invented inline citations; updated `ingest_file()` to check role/department metadata and chunk existence before skipping; isolated `evaluation/runner.py` workflow tests onto a temporary SQLite copy.
- **Analytics Fix:** Scoped `get_project_analytics()` resource workload to filtered project IDs and role-scoped `pending_leave_approvals` in `get_executive_kpis()`.
- **Enterprise UI/UX Redesign:** Added `.streamlit/config.toml` and `app/ui/theme.py` (deep navy sidebar `#0F172A`, clean `#F8FAFC`/`#FFFFFF` surfaces, restrained teal `#0F766E` accent, unified Plotly chart theme), redesigned all 16 pages including Login, Executive Dashboard, AI Operations Assistant (Markdown SQL tables + Execution Trace), Knowledge Base (Upload & Delete), Report Center filters, and replaced deprecated `use_container_width`.
- **Expanded Verification:** **44 / 44 offline Pytest tests passed** (including all 16 UI pages via `AppTest`) and **200 / 200 evaluation cases passed (100.0%)**.
