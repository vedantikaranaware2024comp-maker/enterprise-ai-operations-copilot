# Security Architecture & Threat Controls (`docs/SECURITY.md`)

Security is enforced across every layer (configuration, authentication, database, RAG retrieval, multi-agent orchestration, and logging), never by hiding UI controls alone.

---

## 1. Eliminated Legacy Vulnerabilities
- **No `exec()` or `eval()`:** Removed all LLM-generated Python execution (`query_generator.py`, `employee_data_agent.py`, `query_gen_app.py` archived). Replaced with AST-validated read-only SQL (`app/database/sql_guard.py`).
- **No Hardcoded Credentials:** Removed hardcoded Groq API keys prior to initial commit (`git log -p --all` verified 0 leaked keys). Bootstrap user passwords are read from env vars (`BOOTSTRAP_ADMIN_PASSWORD`, `BOOTSTRAP_DEMO_PASSWORD`) or generated securely at first seed into a gitignored local file (`data/storage/logs/bootstrap_credentials.txt`).

---

## 2. Defense-in-Depth Controls

| Threat | Control Implemented | File(s) |
|---|---|---|
| **SQL Injection & Destructive SQL** | `sqlglot` AST parser rejects multi-statements, `INSERT/UPDATE/DELETE/DROP/ALTER/CREATE/PRAGMA`, dangerous functions (`load_extension`), system schemas (`sqlite_master`), and unallowlisted tables/columns. | `app/database/sql_guard.py` |
| **Driver-Level Read Enforcement** | SQLite opened with `?mode=ro`; PostgreSQL uses `SET TRANSACTION READ ONLY`; SQLite progress handler aborts queries exceeding `SQL_QUERY_TIMEOUT_SECONDS` (5s); `LIMIT <= 200` enforced. | `app/database/session.py`, `app/database/sql_guard.py` |
| **Cross-User / Cross-Role Data Leakage** | Server-side `UserContext` & `require_permission()`. `employee` role SQL queries on `leave_requests`/`leave_balances` are rewritten to `WHERE employee_id = <self>`, `employees.monthly_income` is blocked for `employee`/`manager`, and `users`/`audit_events` are blocked for all roles in Database Agent. | `app/auth/security.py`, `app/database/sql_guard.py` |
| **Unauthorized Document Retrieval** | ChromaDB metadata stores boolean flags (`role_employee`, `role_manager`, `role_hr`, `role_administrator`) and applies `where={"role_<role>": True}` before chunks enter LLM context. | `app/rag/pipeline.py` |
| **Prompt Injection & Self-Approval** | Supervisor pre-checks injection patterns; Workflow Agent cannot approve requests; `decide_leave_request()` blocks `approver.employee_id == requester.employee_id` and enforces manager department scope. | `app/agents/copilot_graph.py`, `app/workflows/leave_workflow.py` |
| **Password & Session Security** | `bcrypt` salted password hashing; HMAC-SHA256 signed session tokens with expiration (`verify_session_token`). | `app/auth/security.py` |
| **Secret Exposure in Logs** | `RedactingFormatter` masks `gsk_...`, `sk-...`, `AIza...`, `ghp_...`, and `password=`/`token=` patterns before console/file logging. `.env` and `data/storage/` are in `.gitignore`. | `app/core/logging_utils.py`, `.gitignore` |
| **Uploaded File Validation** | Knowledge Base uploader restricts extensions to `.pdf`, `.md`, `.txt` and safely rejects corrupted/empty PDFs. | `app/rag/pipeline.py`, `app/ui/pages_operations.py` |

---

## 3. Known Security Limitations (Honest Disclosure)
- Local Streamlit session state relies on an HMAC-signed token stored in `st.session_state`; in multi-node production behind HTTPS, add an external reverse proxy (TLS) and Redis-backed session revocation if immediate remote logout is needed.
- Regex-based prompt-injection detection in `detect_prompt_injection()` is a first-line heuristic; actual safety relies on **hard structural barriers** (read-only AST SQL guard, ChromaDB metadata filters, and server-side RBAC), so even if an injection bypasses the regex, it cannot execute writes or read unauthorized data.
