# System Architecture (`Phase 0` Target Design)

## 1. Existing Architecture (As-Is)

Currently, the repository is a loose set of independent scripts and notebooks without shared configuration, database, authentication, or tests:

```
User -> chatbot.py (Streamlit)
          |-- tools.select_tool()  --> Groq LLM (raw string decision)
          |-- tools.rag_tool()     --> Re-reads prototype PDF -> Ephemeral ChromaDB -> Groq LLM
          '-- tools.query_generator() --> Reads db_files/*.csv -> Groq LLM -> returns raw Python code (unexecuted)

Standalone scripts:
  - run_employee_agent.py -> employee_data_agent.py -> exec(LLM Python code)
  - main.py / query_gen_app.py -> broken (missing employee_db.csv) + exec()
  - notes_pdf.py / notes_app.py / interview.py / first_app.py -> standalone Streamlit prompts
  - whatsapp_bot.py -> broken import + 4-char echo
  - multi_agent.ipynb -> experimental LangGraph StateGraph (not connected to UI)
```

---

## 2. Target Architecture (Enterprise AI Operations Copilot)

The target system uses a layered, modular architecture so every component has one clear job, can be unit-tested offline, and enforces security server-side before returning data to the UI or LLM.

```
+-----------------------------------------------------------------------+
|                     Streamlit Enterprise UI (app/ui/)                 |
|  Auth Gate | Dashboard | AI Assistant | KB | DB | Analytics | Leaves  |
|  Approval Center | User Management | Audit Logs | Eval & Monitoring   |
+-----------------------------------+-----------------------------------+
                                    | (Authenticated UserContext: user_id, role, dept)
                                    v
+-----------------------------------------------------------------------+
|               LangGraph Multi-Agent Orchestrator (app/agents/)        |
|                                                                       |
|  [Supervisor Agent] ---> routes & coordinates multi-step plans        |
|       |---> [RAG Agent]       (Permission-filtered ChromaDB + cites)  |
|       |---> [Database Agent]  (Validated read-only parameterized SQL) |
|       |---> [Analytics Agent] (Deterministic Pandas + charts + PDF)   |
|       |---> [Workflow Agent]  (Leave requests + human-in-the-loop)    |
|       '---> [Verification Agent] (Validates evidence, math & RBAC)    |
+-------+------------------+------------------+------------------+------+
        |                  |                  |                  |
        v                  v                  v                  v
+---------------+  +---------------+  +---------------+  +--------------+
| RAG Pipeline  |  | SQL Data Layer|  | Analytics     |  | Workflow &   |
| (app/rag/)    |  | (app/database)|  | (app/analytics|  | Audit Engine |
| Persistent    |  | SQLAlchemy +  |  | Pandas +      |  | LangGraph    |
| ChromaDB +    |  | Read-Only SQL |  | Plotly +      |  | Checkpointer |
| SHA-256 hashes|  | Validator     |  | ReportLab PDF |  | + Audit Log  |
+---------------+  +---------------+  +---------------+  +--------------+
        \                  |                  |                  /
         v                 v                  v                 v
+-----------------------------------------------------------------------+
|         Core Services & Security (app/core/, app/auth/, app/services/)|
|  Config Validation | Provider-Agnostic LLM Factory | RBAC | Telemetry |
+-----------------------------------------------------------------------+
```

---

## 3. Agent Responsibilities & Boundaries

| Agent | Input | Allowed Tools | Output | Security & Guardrails |
|---|---|---|---|---|
| **Supervisor Agent** | User query + `UserContext` + conversation state | Intent classifier (structured output) | Next agent / final consolidated answer | Max step limit (`max_iterations`) to prevent infinite loops; handles tool failures gracefully. |
| **RAG Agent** | Query + `UserContext` (`role`, `department`) | Persistent ChromaDB retriever (filtered) | Grounded answer + `[filename, page]` citations, or abstention | Chroma `where` filter blocks unauthorized docs **before** prompt construction; abstains if no evidence. |
| **Database Agent** | Natural-language data query + `UserContext` | Schema inspector + Read-Only SQL executor | Structured rows + plain-English explanation | **Zero `exec()`/`eval()`.** SQL AST validation: single `SELECT` only, allowlisted tables/columns, row-scope filtering, timeout, row limit. |
| **Analytics Agent** | Metric/report request + date/dept filters | Deterministic Pandas aggregator + chart/PDF builders | Verified metrics + Plotly chart + CSV/PDF bytes | All math computed deterministically in Python/Pandas; LLM only narrates verified numbers. |
| **Workflow Agent** | Leave action (create, check status, cancel, approve/reject) | Workflow service + LangGraph `interrupt` + Audit logger | Pending request / status / approval state | AI **cannot** approve/reject requests. Idempotency check prevents duplicate submissions. |
| **Verification Agent** | Draft response + tool evidence + `UserContext` | Deterministic rule checks + optional groundedness check | `APPROVED` or `REJECTED` (with reason/retry hint) | Checks numbers match tool output, citations exist in retrieved chunks, and no RBAC leak occurred. |

---

## 4. Implemented Folder Structure

```text
enterprise-ai-operations-copilot/
|-- .streamlit/     # Enterprise Streamlit theme config
|-- app/
|   |-- core/           # config.py, logging_utils.py, exceptions.py
|   |-- services/       # llm.py (GroqLLMClient, LocalFallbackLLMClient, MockLLMClient)
|   |-- auth/           # security.py (bcrypt, HMAC session tokens, RBAC, audit logging)
|   |-- database/       # models.py, session.py, sql_guard.py (sqlglot AST), etl.py
|   |-- rag/            # pipeline.py (Persistent ChromaDB, SHA-256 versioning, role filters)
|   |-- analytics/      # metrics.py (deterministic Pandas KPIs), pdf_report.py (ReportLab)
|   |-- workflows/      # leave_workflow.py (LangGraph interrupt human-in-the-loop)
|   |-- agents/         # copilot_graph.py (LangGraph 6-agent orchestrator)
|   '-- ui/             # theme.py, pages_analytics.py, pages_operations.py, pages_admin.py
|-- archive/
|   |-- prototypes/     # Preserved original standalone Python demos
|   |-- notebooks/      # Preserved original Jupyter learning notebooks
|   |-- reference_docs/ # Archived legacy reference PDF (excluded from active KB)
|   '-- sample_experiments/ # Archived legacy experimental CSVs
|-- data/
|   |-- raw/            # Downloaded public benchmark datasets (IBM HR, Superstore, SCMS, CSAT, PM)
|   |-- documents/      # Active enterprise policies, SOPs, OpenGov HR manual & permissions.json (53 Chroma chunks)
|   '-- storage/        # Runtime SQLite DB, persistent ChromaDB & redacted logs (gitignored)
|-- evaluation/         # build_dataset.py, eval_dataset.json (200 cases), runner.py
|-- tests/
|   |-- unit/           # test_core_and_analytics.py, test_rag_pipeline.py
|   |-- integration/    # test_agents_and_workflows.py (LangGraph + workflow + Streamlit AppTest)
|   '-- security/       # test_security_and_rbac.py (SQLi, RBAC, auth, tokens, prompt injection)
|-- docs/               # Audit, architecture, schema, security, testing, interview prep, logs
|-- scripts/            # seed_db.py, ingest_docs.py, locustfile.py
|-- .env.example
|-- .gitignore
|-- requirements.txt
'-- main.py             # Streamlit entry point with startup validation & auth gate
```
