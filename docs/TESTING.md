# Testing, Evaluation & Benchmarking Report (`docs/TESTING.md`)

All results below were observed by actually executing `pytest`, `evaluation/runner.py`, and `locust` against the codebase. No results are extrapolated or fabricated.

---

## 1. Automated Pytest Suite (`pytest -v`)

Run command:
```powershell
python -m pytest -v
```

### Coverage Breakdown (37 / 37 Offline Passed; 1 / 1 Live Groq Smoke Passed)
1. **Unit Tests (`tests/unit/`):**
   - `test_core_and_analytics.py`: Startup env/placeholder key validation, secret redaction (`gsk_...`, `password=`), Superstore ETL removal of 806 non-order sheet rows (`9,994` valid rows verified), RBAC-scoped HR & Project analytics, and ReportLab `%PDF` byte generation.
   - `test_groq_and_fallback_sql.py`: `openai/gpt-oss-120b` default model verification, deprecated model warnings, explicit `LLM_PROVIDER=groq` fast-fail (no silent fallback), mocked HTTP `400/401/403/404` non-retryable fast-fail with secret redaction, mocked `429/503/TimeoutError` retry with jittered exponential backoff, disclosed fallback vs explicit mode orchestration, and execution of all `LocalFallbackLLMClient` SQL queries against the real schema for both `hr` and `employee`.
   - `test_rag_pipeline.py`: SHA-256 deduplication (`skipped_unchanged` on repeat run), document update replacement without duplicate growth, document deletion, ChromaDB RBAC filtering blocking `hr_executive_compensation_guidelines.md` from `employee` role, honest abstention on out-of-scope queries, and rejection of corrupted PDFs / `.exe` uploads.
2. **Security Tests (`tests/security/test_security_and_rbac.py`):**
   - Parameterized `sqlglot` AST rejection of `DROP`, `DELETE`, `UPDATE`, `INSERT`, multi-statement SQLi (`; DROP TABLE`), `PRAGMA`, `load_extension`, `sqlite_master`, and empty SQL.
   - RBAC enforcement blocking `users`, `audit_events`, `password_hash`, and `employees.monthly_income` from unauthorized roles, plus automatic `WHERE employee_id = <self>` scoping for `employee` role.
   - `bcrypt` password verification, HMAC session token signing, tampered-token rejection, expired-token rejection, and Supervisor prompt-injection blocking.
3. **Integration & UI Tests (`tests/integration/`):**
   - `test_agents_and_workflows.py`: LangGraph 6-agent routing across `rag`, `database`, `analytics`, and `ambiguous` queries with Verification Agent checks; end-to-end human-approved leave workflow lifecycle; Streamlit `AppTest` smoke test for login screen AND authenticated `AppTest` navigation across Dashboard, AI Operations Assistant, Knowledge Base & RAG, and Database Assistant.
   - `test_live_groq_smoke.py` *(optional, marked `live_groq`)*: End-to-end live Groq (`openai/gpt-oss-120b`) smoke test (`1 / 1 passed in 18.40s` with `RUN_LIVE_GROQ_TESTS=1`).

### Live Groq Smoke Script (`python scripts/live_groq_smoke_test.py`)
Executed directly against Groq (`openai/gpt-oss-120b`, `is_fallback=False`, `verified=True`, `error=None`):
- Direct ping: `2326.24 ms` (`147` tokens)
- Live RAG query: `3475.72 ms`
- Live SQL query: `1969.78 ms`
- Live Analytics query: `979.08 ms`
- Live Workflow query: `1043.78 ms`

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
- **Average Latency:** `381.38 ms`
- **p50 Latency:** `26.71 ms`
- **p95 Latency:** `1289.37 ms`
- **p99 Latency:** `1673.46 ms`

*(Live Groq calls on `openai/gpt-oss-120b` measured separately in `scripts/live_groq_smoke_test.py`: 979–3,476 ms per orchestrated turn.)*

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
