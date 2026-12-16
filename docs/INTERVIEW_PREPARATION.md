# Interview Preparation Guide (`docs/INTERVIEW_PREPARATION.md`)

This guide summarizes the real engineering decisions, trade-offs, failure modes, and security guarantees implemented in **Enterprise AI Operations Copilot** so you can explain every component clearly in software engineering and AI engineering interviews.

---

## 1. Two-Minute Elevator Pitch
> "I transformed an early collection of prototype scripts and notebooks into an **Enterprise AI Operations Copilot**—a multi-agent internal operations platform built with Python, LangGraph, persistent ChromaDB, SQLAlchemy, and Streamlit. Instead of unsafe `exec()` calls and ephemeral in-memory vectors, I designed a server-side RBAC architecture with AST-validated read-only SQL, SHA-256 versioned and role-filtered RAG retrieval, deterministic Pandas analytics + ReportLab PDF exports, and a LangGraph human-in-the-loop approval workflow—backed by automated Pytest security/unit/integration tests and a 200-case evaluation suite."

---

## 2. Key Engineering Decisions & How to Explain Them

### Q1: Why did you remove `exec()` and replace it with `sqlglot` AST validation?
- **Problem in original code:** `query_generator.py` and `employee_data_agent.py` executed LLM-generated Python strings directly using `exec()`. A prompt injection or hallucination could run `os.system(...)` or read `.env` secrets.
- **Solution (`app/database/sql_guard.py`):**
  1. Parse generated SQL into an Abstract Syntax Tree (AST) using `sqlglot` (`read="sqlite"`).
  2. Reject multi-statement queries, non-`SELECT` nodes (`INSERT/UPDATE/DELETE/DROP/ALTER/PRAGMA`), and dangerous functions (`load_extension`).
  3. Check every referenced table and column against role-specific allowlists (`users` and `audit_events` are blocked for everyone; `monthly_income` is blocked for `employee` and `manager`).
  4. Rewrite `leave_requests`/`leave_balances` references for `employee` role to filter `WHERE employee_id = <self>` and enforce `LIMIT <= 200`.
  5. Execute on a driver-level read-only connection (`sqlite3` URI `?mode=ro` or PostgreSQL `SET TRANSACTION READ ONLY`) with a query timeout handler.

### Q2: How does your RAG pipeline prevent unauthorized document leaks and duplicate ingestion?
- **Problem in original code:** `tools.py` created an in-memory `chromadb.Client()`, deleted the collection, and re-embedded a legacy prototype PDF on every single query, with no RBAC metadata.
- **Solution (`app/rag/pipeline.py`):**
  1. Uses `chromadb.PersistentClient` stored in `data/storage/chroma/`.
  2. Computes a **SHA-256 content hash** per file and stores it in `document_records`. Unchanged files are skipped on restart; modified files replace only their own `doc_id` chunks.
  3. Stores role boolean flags (`role_employee`, `role_manager`, `role_hr`, `role_administrator`) in ChromaDB metadata and filters **inside ChromaDB (`where={"role_<role>": True}`)** *before* chunks ever reach the LLM prompt.
  4. Uses a hybrid semantic distance threshold (`max_distance = 0.68`) plus borderline content-token overlap check (`distance > 0.58`) so out-of-scope questions abstain honestly instead of hallucinating.

### Q3: Why use LangGraph instead of simple `if/else` routing?
- **Answer:** A plain `if/else` router cannot cleanly support multi-step coordination, verification retries, step limits (`MAX_AGENT_STEPS`), or pausable human approvals.
- In `app/agents/copilot_graph.py`, a typed `StateGraph` connects **Supervisor -> Specialist (RAG / Database / Analytics / Workflow) -> Verification -> Supervisor -> Finalize**.
- In `app/workflows/leave_workflow.py`, LangGraph's `interrupt()` pauses a submitted leave request at `human_approval_gate` until an authorized manager or HR user approves or rejects it—enforcing that **the AI can never approve its own request**.

### Q4: Why compute Analytics in Pandas instead of letting the LLM calculate numbers?
- **Answer:** LLMs are probabilistic token predictors and frequently make arithmetic or aggregation errors. In `app/analytics/metrics.py`, all KPIs (attrition rate, project budget utilization, Superstore revenue/cost/profit margins, SCMS on-time delivery %, support CSAT averages) are computed deterministically in SQL + Pandas, and `app/analytics/pdf_report.py` renders those verified numbers into ReportLab PDFs.

### Q5: How did you handle missing/expired API keys without breaking testability?
- **Answer:** All LLM calls go through `app/services/llm.py` (`BaseLLMClient`). When `GROQ_API_KEY` is missing or invalid, `validate_startup_config()` warns clearly and activates `LocalFallbackLLMClient` (always flagged `is_fallback=True`, never pretending to be a live model), while `MockLLMClient` enables deterministic offline Pytest runs.

### Q6: How did you clean and integrate public datasets honestly?
- **Answer:** Inspected raw schemas and fixed real data defects (e.g., removing 806 appended non-order sheet rows from `superstore_sales.csv`, parsing mixed `D/M/YY` dates and `$` strings in `project_management.csv`, preserving `NULL` CSAT on unresolved support tickets, and avoiding artificial foreign keys between unrelated public benchmarks).
