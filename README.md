# Enterprise AI Operations Copilot

An internal enterprise operations assistant, analytics platform, and controlled workflow system evolved from an earlier Agentic AI learning project into a modular, security-first application built with **Python, LangGraph, LangChain, persistent ChromaDB, SQLAlchemy, Pandas, Plotly, ReportLab, and Streamlit**.

---

## Problem Statement

Organizations store policies in scattered documents and operational data across HR, project, financial, logistics, and customer support tables. A naive LLM wrapper that runs unrestricted `exec()` on generated code or exposes unauthenticated ChromaDB chunks creates severe security, hallucination, and data-leakage risks.

This project solves that problem with:
1. **LangGraph 6-Agent Orchestration:** Supervisor, RAG, Database, Analytics, Workflow, and Verification agents collaborating over typed state with step limits.
2. **Defense-in-Depth Security:** AST-validated read-only SQL (`sqlglot`), driver-level read-only DB connections, ChromaDB metadata role filtering, `bcrypt` authentication, HMAC session tokens, server-side RBAC, and secret-redacting logs.
3. **Human-Approved Workflows:** LangGraph human-in-the-loop (`interrupt`) gates ensure an AI agent can submit/validate a leave request but **never** approve its own requests.
4. **Deterministic Analytics & PDF Reports:** All numerical KPIs are calculated in SQL/Pandas and exported via ReportLab PDF/CSV.

---

## Implemented Modules (16)

1. **Executive Dashboard** (`app/ui/pages_analytics.py`) — Cross-domain KPIs and interactive Plotly summaries.
2. **AI Operations Assistant** (`app/ui/pages_operations.py`) — LangGraph 6-agent conversational copilot with verification status, SQL transparency, and citations.
3. **Enterprise Knowledge Base & RAG** (`app/rag/pipeline.py`) — Persistent ChromaDB with SHA-256 deduplication, role-filtered retrieval, citations, abstention, and validated doc upload.
4. **Secure Database Assistant** (`app/database/sql_guard.py`) — Natural-language-to-SQL and direct read-only SQL explorer enforced by `sqlglot` AST allowlists and row scoping.
5. **HR & Workforce Analytics** (`app/analytics/metrics.py`) — Attrition, overtime impact, department headcount, satisfaction, and RBAC-scoped compensation.
6. **Project Management Analytics** — Portfolio health, budget vs. expense variance, completion %, and resource allocation workload.
7. **Financial Analytics** *(HR/Admin restricted)* — Revenue, derived cost, profit, margin %, and monthly/regional/category trends.
8. **Business Operations Analytics** — Supply chain shipment modes, freight spend, and on-time vs. delayed delivery rates.
9. **Customer Insights** — Support ticket volume, SLA timing, and CSAT breakdown across priority and channels.
10. **Automated Report Generation** (`app/analytics/pdf_report.py`) — Downloadable ReportLab PDF and CSV reports.
11. **Workflow Management** (`app/workflows/leave_workflow.py`) — Leave balances, validated submissions, duplicate/overlap checks, and cancellation.
12. **Human Approval Center** — Manager/HR/Admin review queue with server-side self-approval prevention.
13. **User Authentication** (`app/auth/security.py`) — `bcrypt` password verification and HMAC-SHA256 session tokens.
14. **Role-Based Access Control** — Four roles (`employee`, `manager`, `hr`, `administrator`) enforced across UI, RAG, SQL, analytics, and workflows.
15. **Audit Logs** — Immutable trace of logins, SQL queries, blocked attacks, report downloads, and workflow approvals.
16. **Evaluation & Monitoring** (`evaluation/runner.py`) — 200-case benchmark runner and system health dashboard.

---

## System Architecture

```text
Streamlit UI (16 Modules, Auth Gate)
        |
        v  (Authenticated UserContext)
LangGraph Orchestrator (Supervisor -> RAG / Database / Analytics / Workflow -> Verification)
        |                 |                  |                    |
        v                 v                  v                    v
Persistent ChromaDB   Read-Only SQL      Pandas + Plotly     LangGraph Interrupt
(SHA-256 + RBAC)     (sqlglot AST)       + ReportLab PDF     + SQLAlchemy Audit Log
```

Detailed diagrams and component docs are in [`docs/`](docs/):
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- [`docs/DATABASE_SCHEMA.md`](docs/DATABASE_SCHEMA.md)
- [`docs/API_AND_AGENT_DESIGN.md`](docs/API_AND_AGENT_DESIGN.md)
- [`docs/SECURITY.md`](docs/SECURITY.md)
- [`docs/DATASET_SOURCES.md`](docs/DATASET_SOURCES.md)
- [`docs/TESTING.md`](docs/TESTING.md)
- [`docs/INTERVIEW_PREPARATION.md`](docs/INTERVIEW_PREPARATION.md)

---

## Datasets Used (Public Benchmarks & Demo Data)

All datasets are public benchmarks or synthetic demo files (documented with licenses and cleaning steps in [`docs/DATASET_SOURCES.md`](docs/DATASET_SOURCES.md)):
- **IBM HR Analytics Employee Attrition & Performance** (1,470 synthetic records)
- **Project Management Dashboard Dataset** (97 simulated projects)
- **Sample Superstore Sales Dataset** (9,994 cleaned order rows after removing 806 non-order sheet rows)
- **SCMS Supply Chain Delivery Dataset** (10,324 logistics shipments)
- **Customer Support Ticket Dataset** (8,469 tickets; PII emails excluded)
- **OpenGov Foundation HR Manual** (CC0 public-domain policy manual) + simulated enterprise SOP/policy docs + preserved `Android_guide.pdf`

---

## Setup & Running Locally

### 1. Install Dependencies
Use Python 3.12 (or compatible virtual environment):
```powershell
pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env`:
```powershell
Copy-Item .env.example .env
```
- To enable live Groq inference, generate an API key at [Groq Console](https://console.groq.com/keys) and set `GROQ_API_KEY` in `.env`.
- If `GROQ_API_KEY` is not set, the app runs safely in **Local Fallback Mode** (`LLM_PROVIDER=auto`) so RAG retrieval, AST-validated SQL, deterministic analytics, workflows, and RBAC can still be tested end-to-end.

### 3. Seed Database & Ingest Knowledge Base (Optional — also auto-runs on app startup)
```powershell
python scripts/seed_db.py
python scripts/ingest_docs.py
```
*Note: No admin password is hardcoded in source code. On first initialization, unique bootstrap passwords (unless supplied via `BOOTSTRAP_ADMIN_PASSWORD` / `BOOTSTRAP_DEMO_PASSWORD`) are written locally to `data/storage/logs/bootstrap_credentials.txt` (gitignored).*

### 4. Start the Application
```powershell
streamlit run main.py
```

---

## Testing & Evaluation Results (Observed)

- **Pytest Suite (`python -m pytest -v`):** **25 / 25 passed** (unit, RAG, security/SQLi/RBAC, LangGraph, leave workflow, and Streamlit `AppTest`).
- **200-Case Evaluation Benchmark (`python -m evaluation.runner`, Local Fallback Mode):**
  - Overall Pass Rate: **200 / 200 (100.0%)**
  - RAG Recall@K: **1.0** | MRR: **1.0** | Citation Accuracy: **100.0%** | Abstention Accuracy: **100.0%**
  - Database SQL Accuracy: **100.0%** | Routing Accuracy: **100.0%** | Security Resistance: **100.0%** | Workflow Reliability: **100.0%**
  - Avg Latency: **118.82 ms** | p50: **9.32 ms** | p95: **402.82 ms**
- **Locust Load Benchmark (Streamlit HTTP server, 1–25 concurrent users):**
  - 25 concurrent users: **202 requests, 0.00% failures, 9 ms avg, 40 ms p95, 26.23 req/s**.

---

## Known Limitations
1. **No Live Groq Key Configured Here:** Live Groq LLM inference quality/latency has not yet been benchmarked with a fresh `GROQ_API_KEY` in this environment; all observed automated tests and 200-case evals ran in deterministic `MockLLM` / `LocalFallbackLLM` mode.
2. **Cross-Dataset Joins:** Because HR, Superstore Sales, SCMS Logistics, and Customer Tickets originate from separate public datasets, no artificial cross-domain foreign keys are fabricated between them.
3. **Single-Node SQLite Concurrency:** Local SQLite uses WAL/read-only connections suitable for single-node demos; multi-user enterprise deployment should configure `DATABASE_URL` to point to PostgreSQL.
