# Testing, Evaluation & Verification Report (`docs/TESTING_REPORT.md`)

All metrics below were observed directly from running the test suites, evaluation runner, and live server checks in this repository. Offline/mocked tests and live Groq API tests are reported separately.

---

## 1. Automated Pytest Suite (Offline / Mocked / Fallback)

Command:
```cmd
"C:\Users\Vedantika\anaconda3\envs\mmcoe_env\python.exe" -m pytest -v -m "not live_groq"
```
Result: **47 / 47 passed in 113.49s** (`1 deselected` — optional `live_groq` marker).

| Test Module | Tests | Verified Scope |
|---|---:|---|
| `tests/unit/test_core_and_analytics.py` | 7 | Placeholder `GROQ_API_KEY` validation, secret redaction (`gsk_`, `password=`), Superstore cleaning (`9,994` rows), RBAC-scoped HR & Project KPIs, raw SQLite parity across all 6 dashboards + HR department leave filtering, empty filter handling, ReportLab `%PDF` export |
| `tests/unit/test_groq_and_fallback_sql.py` | 11 | `openai/gpt-oss-120b` default model, deprecated model warning, strict `LLM_PROVIDER=groq` fast-fail, mocked HTTP `400/401/403/404` non-retryable fast-fail + secret redaction, mocked `429/503/TimeoutError` jittered backoff, disclosed fallback vs. explicit failure, execution of all fallback SQL queries for `hr` and `employee` |
| `tests/unit/test_rag_pipeline.py` | 7 | SHA-256 deduplication, metadata/role change re-ingestion, exclusion of legacy prototype PDF & safe ChromaDB stale chunk purge, explicit `permissions.json` + content-sensitivity RBAC enforcement, fail-closed defaults, honest abstention, corrupted PDF & `.exe` rejection |
| `tests/security/test_security_and_rbac.py` | 14 | `sqlglot` AST blocking (`DROP`, `DELETE`, `UPDATE`, `INSERT`, multi-statement SQLi, `PRAGMA`, `load_extension`, `sqlite_master`, `UNION SELECT ... FROM users`, comment-obfuscated SQLi, blank SQL), table/column/row RBAC scoping, `bcrypt` + HMAC session tokens, prompt-injection blocking |
| `tests/integration/test_agents_and_workflows.py` | 8 | LangGraph 6-agent routing, **Verification Agent failure checks** (DB error, Analytics auth error, RAG invented citation), chatbot leave clarification gate (asks for missing details instead of default dates), human-approved leave lifecycle (submit, duplicate block, self-approval block, manager approval, balance update), cancellation & date validation, login screen + **authenticated Streamlit `AppTest` navigation & theme CSS verification across all 16 UI modules** |

---

## 2. 200-Case Evaluation Benchmark (`evaluation/runner.py`)

Executed in **Local Fallback Mode** (`llm_mode: "fallback"`) with mutating workflow/security cases isolated onto a temporary SQLite copy so production/demo data remains untouched:

- **Overall Pass Rate:** **200 / 200 (100.0%)** (`failures: []`)
- **RAG (50 cases):** Recall@K `1.000`, Precision@K `0.813`, MRR `1.000`, Citation Accuracy `100.0%`, Abstention Accuracy `100.0%`
- **Database SQL (40 cases):** SQL Execution & Guard Accuracy `100.0%`
- **Agent Routing (30 cases):** Routing Accuracy `100.0%`
- **Ambiguous / Out-of-Scope (25 cases):** `100.0%`
- **Security & Prompt Injection (25 cases):** `100.0%`
- **Workflow & Failure Handling (30 cases):** `100.0%`
- **Latency (fallback mode):** Avg `122.4 ms`, p50 `11.76 ms`, p95 `405.2 ms`, p99 `443.43 ms`

---

## 3. Live Groq API Verification (`openai/gpt-oss-120b`) & Live Server Check

Executed against the live Groq API (`RUN_LIVE_GROQ_TESTS=1`) and live Streamlit HTTP server after all final code changes:

- **Live Groq Pytest Smoke Test:**
  ```cmd
  "C:\Users\Vedantika\anaconda3\envs\mmcoe_env\python.exe" -m pytest -m live_groq -v
  ```
  Result: **`tests/integration/test_live_groq_smoke.py::test_live_groq_smoke_end_to_end PASSED [100%]`** (`1 passed, 47 deselected in 8.80s`, `is_fallback=False`).
- **Live Streamlit Server HTTP Check (`127.0.0.1:8514`):**
  - `/_stcore/health`: `200 ok`
  - `/`: `200 bytes=6463`
