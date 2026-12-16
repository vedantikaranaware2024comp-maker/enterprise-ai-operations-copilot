# Existing Project Audit (`Phase 0`)

**Audit Date:** 2026-12-14  
**Repository:** `https://github.com/vedantikaranaware2024comp-maker/enterprise-ai-operations-copilot`  
**Local Workspace:** `C:\Users\Vedantika\OneDrive\Desktop\agentic ai`

This audit is based directly on inspecting every file in the workspace, running Python syntax checks (`py_compile`), auditing imports, checking Python environments, and scanning Git history.

---

## 1. Inventory of Existing Files

| File / Folder | Type | Purpose in Existing Repo | Current Status |
|---|---|---|---|
| `tools.py` | Python module | Tool router (`select_tool`), PDF RAG (`rag_tool`), CSV code-gen (`query_generator`) | Partially works (ephemeral ChromaDB, unexecuted query string) |
| `chatbot.py` | Streamlit app | Chat UI calling `select_tool`, `query_generator`, `rag_tool` | Partially works / broken integration with `query_generator` |
| `multi_agent.ipynb` | Notebook | LangGraph `StateGraph` prototype (`Supervisor_Agent`, `Select_Agent`, `DB_Agent`, `Files_Agent`) | Prototype only; `DB_Agent` returns raw Python code string |
| `RAG_pipeline.ipynb` | Notebook | Step-by-step PDF RAG notebook on `Android_guide.pdf` | Learning prototype (works manually cell-by-cell with valid key) |
| `query_generator.py` | Python module | Single-CSV natural-language-to-Pandas `exec()` runner | Unsafe (`exec()`), broken prompt line wrap |
| `employee_data_agent.py` | Python module | Multi-CSV (`details`, `leaves`, `projects`) Pandas `exec()` runner | Unsafe (`exec()`) |
| `run_employee_agent.py` | CLI script | Interactive CLI wrapper for `employee_data_agent.py` | Depends on unsafe `exec()` |
| `main.py` | CLI script | Calls `query_generator` on `employee_db.csv` | Broken (`employee_db.csv` does not exist) |
| `query_gen_app.py` | Streamlit app | Streamlit UI running `exec(response.content)` on `employee_db.csv` | Broken (`employee_db.csv` missing) + critically unsafe `exec()` |
| `query_gen.ipynb` | Notebook | Early Pandas code-generation notebook | Obsolete learning notebook (`employee_db.csv` missing) |
| `notes_pdf.py` | Streamlit app | Engineering notes generator + ReportLab Markdown-to-PDF exporter | Standalone demo; `create_pdf()` is reusable |
| `notes_app.py` | Streamlit app | Engineering notes generator (Markdown download) | Standalone learning demo |
| `interview.py` | Streamlit app | Technical interview question generator | Standalone learning demo |
| `first_app.py` | Streamlit app | Early medicine/home-remedy prompt app | Broken (`response.text` attribute error), unrelated demo |
| `whatsapp_bot.py` | Flask app | Minimal Twilio webhook skeleton | Broken (`from multi_agent import *` fails; echoes 4 chars) |
| `basic.ipynb` | Notebook | Early Groq LLM prompt-testing notebook | Learning scratchpad |
| `multi_agent_code.py` | Python file | Empty file (0 bytes) | Empty placeholder |
| `archive/reference_docs/Android_guide.pdf` | Archived PDF (2.8 MB) | Legacy RAG demo PDF removed from enterprise KB & ChromaDB | Archived (not in active app) |
| `data/documents/*.md` | 5 Markdown docs | Enterprise policies, SOPs, confidential HR doc, OpenGov HR manual | Active in ChromaDB (53 chunks) |
| `data/raw/*.csv` | 5 Public CSVs | Cleaned & loaded into SQLite (`employees`, `projects`, `sales_orders`, `supply_chain_shipments`, `customer_tickets`) | Active ETL sources |
| `archive/sample_experiments/*.csv` | 3 Legacy toy CSVs | Original experimental CSVs (unused by `etl.py`) | Archived |
| `.env`, `.env.example`, `.gitignore`, `README.md` | Config & Docs | Added during GitHub upload prep | `.env` ignored by Git; `.env.example` & `README.md` active |

---

## 2. Assessment Summary

### What Currently Works
- **Python syntax:** All 13 `.py` files pass `py_compile` without syntax errors (after the credential cleanup done before the initial GitHub commit).
- **Git repository:** Initialized on branch `main`, connected to `origin` (`enterprise-ai-operations-copilot`), 1 clean commit (`9aefce0`) with **zero** leaked secrets in Git history (`git log -p --all` verified).
- **ReportLab PDF builder (`notes_pdf.py` -> `create_pdf`):** Cleanly converts Markdown headings, bold/italic text, lists, and Markdown tables into A4 PDF bytes in memory.
- **Demo CSV parsing:** `employee_details.csv` (4 rows) and `employee_leaves.csv` (5 rows) contain synthetic, non-sensitive test data.
- **Notebook prototype evidence:** Saved outputs in `RAG_pipeline.ipynb` and `multi_agent.ipynb` confirm the original author successfully ran basic ChromaDB retrieval and LangGraph routing in `mmcoe_env` (Python 3.12).

### What Partially Works
- **`tools.py` + `chatbot.py`:** Tool routing and RAG retrieval run conceptually, but `rag_tool` wipes and rebuilds an in-memory ChromaDB collection on every query, and `query_generator` returns Python source code instead of executing and returning a readable answer.
- **`multi_agent.ipynb`:** Demonstrates a LangGraph `StateGraph` with supervisor routing, but `DB_Agent` returns unexecuted Pandas code strings (`result = tables["employee_details"].shape[0]`) and there is no verification, error handling, or persistence.
- **`employee_data_agent.py` + `run_employee_agent.py`:** Can query the 3 CSVs in root, but relies on unsafe `exec()` and lacks validation, access control, or error handling.

### What Is Broken
- **`main.py`, `query_gen_app.py`, `query_gen.ipynb`:** Reference `employee_db.csv`, which does not exist in the workspace.
- **`whatsapp_bot.py`:** Imports `from multi_agent import *`, which raises `ModuleNotFoundError` because no `multi_agent.py` exists.
- **`first_app.py`:** Calls `response.text` on a LangChain `AIMessage` (other working scripts use `response.content`).
- **`chatbot.py` + `tools.py` integration:** `chatbot.py` passes `question` to `tools.query_generator()`, which returns raw unexecuted Python code and does not return an answer.
- **Environment reproducibility:** Default system Python (`C:\Python314\python.exe`) does not have `langchain_groq`, `langgraph`, `chromadb`, `pypdf`, `python-dotenv`, `reportlab`, `flask`, or `twilio` installed; no `requirements.txt` exists in the repo.

### What Is Unsafe
1. **Arbitrary code execution (`exec()`):** `query_generator.py`, `employee_data_agent.py`, and `query_gen_app.py` run LLM-generated strings directly via Python `exec()`. A prompt injection or bad model output can execute OS commands or read `.env`.
2. **No authentication or authorization:** Anyone opening Streamlit can attempt to query all employee salaries, leaves, and documents.
3. **No document permission filtering:** Any document loaded into ChromaDB is visible to every user.
4. **No human-in-the-loop controls or audit logs:** There is no workflow engine, approval gate, or traceability.
5. **Expired / previously exposed credentials:** Five files previously contained a hardcoded Groq API key (cleaned prior to commit `9aefce0`), and the user confirmed earlier demo credentials are expired.

---

## 3. Reuse, Redesign, and Future Removal Plan

- **Verification Agent failure propagation (`app/agents/copilot_graph.py`):** **FIXED.** Database errors, Analytics authorization errors, RAG invented/missing citations, and Workflow errors now set `verification_passed = False` and prevent retries on security/authorization errors.
- **RAG metadata update check (`app/rag/pipeline.py`):** **FIXED.** `ingest_file()` now verifies `allowed_roles`, `department`, and live ChromaDB chunk presence before returning `skipped_unchanged`.
- **Unwanted `Android_guide.pdf` & `data/sample/` clutter:** **FIXED.** Removed `android_guide` (114 chunks) from persistent ChromaDB + `document_records`, archived `Android_guide.pdf` and experimental CSVs under `archive/`, leaving 53 pure enterprise knowledge chunks.
- **Project workload filter mismatch (`app/analytics/metrics.py`):** **FIXED.** `get_project_analytics()` now scopes resource allocation workload to the filtered project IDs.
  - `tools.py` (concept of tool selection, PDF extraction/chunking): Refactor into modular `app/rag/` and `app/agents/`.
  - `multi_agent.ipynb` (LangGraph `StateGraph` supervisor pattern): Evolve into `app/agents/graph.py`.
  - `employee_details.csv`, `employee_leaves.csv`, `employee_projects.csv`: Clean up (fix blank line and orphan `employee_id=105`) and move into `data/sample/` as seed data for the relational database.
- **Must Be Redesigned:**
  - RAG pipeline (persistent ChromaDB, document hashing/versioning, role-filtered retrieval, citations, abstention).
  - Database querying (replace `exec()` with read-only validated parameterized SQL over a normalized relational schema).
  - Multi-agent system (6 specialized LangGraph agents with Verification Agent and step limits).
  - User interface (multi-page role-aware Streamlit enterprise console).
  - Configuration & LLM provider layer (centralized startup validation + provider abstraction).
- **Candidates for Removal (after user confirmation in Phase 1):**
  - Unrelated learning demos: `first_app.py`, `interview.py`, `notes_app.py`, `basic.ipynb`, `whatsapp_bot.py`
  - Empty / broken duplicates: `multi_agent_code.py`, `main.py`, `query_gen_app.py`, `query_gen.ipynb`, duplicate root CSVs (once moved to `data/sample/`)

---

## 4. Required Dependencies & API Credentials

- **API Credentials Needed:**
  - `GROQ_API_KEY` (required for Groq LLM inference via `langchain-groq`). Generate at [Groq Console](https://console.groq.com/keys).
  - Optional future/configurable provider key (e.g., `OPENAI_API_KEY` or local Ollama URL) supported via the provider abstraction layer so the app is not locked to one vendor.
  - Embeddings: Can run locally via ChromaDB's default ONNX `all-MiniLM-L6-v2` (already cached locally during earlier notebook run) or `sentence-transformers` without requiring a separate paid embedding API key.
- **Core Python Dependencies:** `streamlit`, `langchain`, `langchain-groq`, `langchain-text-splitters`, `langgraph`, `chromadb`, `pypdf`, `pandas`, `pydantic`, `pydantic-settings`, `python-dotenv`, `sqlalchemy`, `sqlglot`, `reportlab`, `plotly`, `bcrypt`, `pytest`, `locust`.

---

## 5. Recommended Implementation Sequence

Follow Phases **0 -> 11** incrementally, validating and committing each phase before advancing:
1. **Phase 1:** Restructuring, `requirements.txt`, virtual environment, config/env validation, LLM provider abstraction, archiving/removing approved obsolete demos.
2. **Phase 2:** Pytest baseline + mocked LLM + evaluation harness foundation.
3. **Phase 3:** Persistent, permission-filtered RAG pipeline + RAG evaluation metrics.
4. **Phase 4:** LangGraph 6-agent orchestration + routing/verification tests.
5. **Phase 5:** Normalized relational database + read-only SQL agent + SQL security validation.
6. **Phase 6:** Deterministic analytics + charts + ReportLab PDF/CSV report exports.
7. **Phase 7:** Human-approved leave-request workflow (LangGraph checkpointer + `interrupt`).
8. **Phase 8:** Password authentication + RBAC across UI, RAG, SQL, analytics, and workflows.
9. **Phase 9:** Telemetry, structured logging, cost/latency tracking, and optimization experiments.
10. **Phase 10:** Security/prompt-injection/SQLi testing + 200-case evaluation + Locust load testing.
11. **Phase 11:** Deployment packaging, complete documentation, and final validation.
