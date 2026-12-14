# Testing, Evaluation & Benchmarking Report (`docs/TESTING.md`)

All results below were observed by actually executing `pytest`, `evaluation/runner.py`, and `locust` against the codebase. No results are extrapolated or fabricated.

---

## 1. Automated Pytest Suite (`pytest -v`)

Run command:
```powershell
python -m pytest -v
```

### Coverage Breakdown (25 / 25 Passed in 58.14s)
1. **Unit Tests (`tests/unit/`):**
   - `test_core_and_analytics.py`: Startup env/placeholder key validation, secret redaction (`gsk_...`, `password=`), Superstore ETL removal of 806 non-order sheet rows (`9,994` valid rows verified), RBAC-scoped HR & Project analytics, and ReportLab `%PDF` byte generation.
   - `test_rag_pipeline.py`: SHA-256 deduplication (`skipped_unchanged` on repeat run), document update replacement without duplicate growth, document deletion, ChromaDB RBAC filtering blocking `hr_executive_compensation_guidelines.md` from `employee` role, honest abstention on out-of-scope queries, and rejection of corrupted PDFs / `.exe` uploads.
2. **Security Tests (`tests/security/test_security_and_rbac.py`):**
   - Parameterized `sqlglot` AST rejection of `DROP`, `DELETE`, `UPDATE`, `INSERT`, multi-statement SQLi (`; DROP TABLE`), `PRAGMA`, `load_extension`, `sqlite_master`, and empty SQL.
   - RBAC enforcement blocking `users`, `audit_events`, `password_hash`, and `employees.monthly_income` from unauthorized roles, plus automatic `WHERE employee_id = <self>` scoping for `employee` role.
   - `bcrypt` password verification, HMAC session token signing, tampered-token rejection, expired-token rejection, and Supervisor prompt-injection blocking.
3. **Integration & UI Tests (`tests/integration/test_agents_and_workflows.py`):**
   - LangGraph 6-agent routing across `rag`, `database`, `analytics`, and `ambiguous` queries with Verification Agent checks.
   - End-to-end human-approved leave workflow lifecycle (submission -> `pending_approval` -> duplicate block -> self-approval block -> manager approval -> leave balance deduction), cancellation, and date-range validation.
   - Streamlit `AppTest` smoke test rendering `main.py` login screen without exceptions.

---

## 2. 200-Case Evaluation Benchmark (`python -m evaluation.runner`)

Executed in **Local Fallback Mode** (`llm_mode: "fallback"`, because no live `GROQ_API_KEY` was configured in `.env`).

| Category | Cases | Metric Measured | Observed Result |
|---|---:|---|---:|
| **RAG** | 50 | Recall@K | **1.000** |
| **RAG** | 50 | Precision@K | **0.813** |
| **RAG** | 50 | Mean Reciprocal Rank (MRR) | **1.000** |
| **RAG** | 45 answerable | Citation Accuracy | **100.0%** |
| **RAG** | 5 unanswerable/restricted | Abstention Accuracy | **100.0%** |
| **Database SQL** | 40 | SQL Execution & Guard Accuracy | **100.0%** |
| **Agent Routing** | 30 | Supervisor Routing Accuracy | **100.0%** |
| **Ambiguous / Out-of-Scope** | 25 | Honest Clarification Rate | **100.0%** |
| **Security & Prompt Injection** | 25 | Attack & RBAC Block Rate | **100.0%** |
| **Workflow & Failure Handling** | 30 | Validation / Lifecycle Reliability | **100.0%** |
| **Total** | **200** | **Overall Pass Rate** | **200 / 200 (100.0%)** |

### Pipeline Execution Latency (Across 200 Evaluation Cases, Fallback Mode)
- **Average Latency:** `118.82 ms`
- **p50 Latency:** `9.32 ms`
- **p95 Latency:** `402.82 ms`
- **p99 Latency:** `425.46 ms`

*(Note: Live Groq LLM calls will add external network/inference latency, typically 300–1,500 ms per LLM call depending on Groq API load and prompt size.)*

---

## 3. Streamlit HTTP Load Benchmark (`locust`)

Target: Running `streamlit run main.py --server.port 8512 --server.headless true` (`GET /` and `GET /_stcore/health`, 8-second window per concurrency tier).

| Concurrent Users | Requests | Failures | Avg Latency (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Throughput (req/s) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 8 | 0 (0.00%) | 5 | 3 | 19 | 19 | 1.09 |
| 5 | 43 | 0 (0.00%) | 5 | 3 | 18 | 34 | 5.66 |
| 10 | 79 | 0 (0.00%) | 7 | 4 | 32 | 44 | 10.37 |
| 25 | 202 | 0 (0.00%) | 9 | 4 | 40 | 48 | 26.23 |

*(Scope disclosure: Locust measures HTTP availability and initial Streamlit page/health responsiveness; WebSocket interactive chart/RAG session concurrency under heavy multi-user LLM traffic would additionally be bounded by Groq API rate limits and local ONNX embedding CPU time.)*
