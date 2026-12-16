# Existing Issues Register (`Phase 0`)

Every issue below was observed directly in the repository files, Python checks, or dataset inspection.

---

## Critical Security & Safety Issues

| ID | File(s) | Issue | Resolution Status |
|---|---|---|---|
| SEC-01 | Legacy `query_generator.py`, `employee_data_agent.py`, `query_gen_app.py` | Arbitrary Python `exec()` on LLM output | **Resolved:** Legacy files archived; active paths use `sqlglot` AST read-only SQL (`app/database/sql_guard.py`). |
| SEC-02 | Legacy 5 prototype files | Hardcoded Groq API key | **Resolved:** Cleaned prior to initial Git commit; `.env` gitignored; logger redacts keys. |
| SEC-03 | Legacy `chatbot.py`, `tools.py` | No auth/RBAC | **Resolved:** `bcrypt` + HMAC sessions + server-side RBAC (`app/auth/security.py`). |
| SEC-04 | Legacy `tools.py` | No ChromaDB RBAC filtering | **Resolved:** Role boolean flags filtered inside Chroma `where` clauses (`app/rag/pipeline.py`). |
| VER-01 | `app/agents/copilot_graph.py` | Verification Agent previously logged DB/Analytics errors without setting `verification_passed = False` | **Resolved:** Errors, missing SQL/KPIs, and ungrounded inline citations now fail verification (`False`). |
| RAG-04 | `app/rag/pipeline.py` & `data/documents/` | Legacy prototype PDF (114 chunks) and missing metadata-change re-index check | **Resolved:** Purged legacy prototype chunks from ChromaDB, excluded PDF from active KB, and enforced explicit ACL manifest (`permissions.json`) + content scan before skipping. |
| AN-01 | `app/analytics/metrics.py` | `get_project_analytics` workload did not filter by `status_filter` | **Resolved:** Resource allocation filtered to matching `proj_df["id"]`. |

---

## Functional Bugs & Broken Code

| ID | File(s) | Issue | Observed Effect | Planned Fix |
|---|---|---|---|---|
| BUG-01 | `main.py`, `query_gen_app.py`, `query_gen.ipynb` | Hardcode `'employee_db.csv'`, which does not exist in the folder. | `FileNotFoundError` at startup/execution. | Retire obsolete scripts (`Phase 1`) and use normalized DB seeded from verified sample data (`Phase 5`). |
| BUG-02 | `whatsapp_bot.py` | `from multi_agent import *` references a non-existent module; webhook only echoes `msg[:2] + msg[-2:]`. | `ModuleNotFoundError` on run; no AI functionality. | Retire unused Twilio/WhatsApp skeleton (`Phase 1`). |
| BUG-03 | `chatbot.py`, `tools.py` | `chatbot.py` calls `query_generator(question)` expecting an answer string, but `tools.query_generator()` returns unexecuted Python code (`result.content`). | Chatbot prints raw Python code instead of answering the question. | Replace with structured Database Agent returning executed results + plain-English explanation (`Phase 4`, `Phase 5`). |
| BUG-04 | `chatbot.py` | Hardcodes mismatched casing for legacy prototype PDF filename. | Works only on case-insensitive Windows; breaks on Linux/Docker. | Store document paths/metadata cleanly in ingestion registry (`Phase 3`). |
| BUG-05 | `query_generator.py` | Lines 35–36 contain broken string wrap: `df['co\n   lumn']`. | Corrupts prompt instruction sent to LLM. | Replace module in `Phase 5`. |
| BUG-06 | `first_app.py` | Line 19 accesses `response.text` instead of `response.content`. | Fails at runtime on button click. | Retire unrelated medicine demo (`Phase 1`). |
| BUG-07 | `multi_agent_code.py` | Empty 0-byte file. | Dead clutter in repo root. | Remove after user approval (`Phase 1`). |

---

## RAG & Performance Design Flaws

| ID | File(s) | Issue | Impact | Planned Fix |
|---|---|---|---|---|
| RAG-01 | `tools.py` (`rag_tool`) | Instantiates ephemeral `chromadb.Client()`, deletes all existing IDs, re-reads the entire PDF, re-chunks, and re-embeds on **every single question**. | Extremely slow, wastes CPU/RAM, cannot scale beyond 1 tiny PDF, loses index on restart. | Use `chromadb.PersistentClient`, SHA-256 deduplication, incremental ingestion, and update/delete support (`Phase 3`). |
| RAG-02 | `tools.py` (`rag_tool`) | No page numbers or chunk provenance stored in ChromaDB metadata. | Cannot verify or cite source document + page number accurately. | Extract page-level text and store `doc_id`, `filename`, `page_number`, `section`, `content_hash` (`Phase 3`). |
| RAG-03 | `tools.py` (`select_tool`) | Free-text LLM output check (`if decision == "query_generator": ... else: rag_tool`) with no validation or ambiguity handling. | Any unexpected LLM formatting silently routes to `rag_tool`. | Use structured Pydantic routing output + explicit ambiguous/unsupported handling + Verification Agent (`Phase 4`). |

---

## Data, Environment & Engineering Gaps

| ID | File(s) | Issue | Impact | Planned Fix |
|---|---|---|---|---|
| DATA-01 | `employee_leaves.csv` | Row 6 references `employee_id = 105`, which does not exist in `employee_details.csv` (IDs 101–104). | Referential integrity failure if loaded directly with foreign keys. | Clean demo seed data or add employee `105` cleanly during DB seeding (`Phase 5`). |
| DATA-02 | `employee_projects.csv` | Leading blank line before CSV header; CSVs duplicated in root and `db_files/`. | Confusing source of truth. | Consolidate clean sample files under `data/sample/` (`Phase 1`). |
| ENV-01 | Project root | No `requirements.txt` or `pyproject.toml`; default system Python (`Python 3.14`) lacks LangChain/LangGraph/ChromaDB (`mmcoe_env` conda env on Python 3.12 was used previously). | Project cannot be reproduced cleanly by another developer or CI. | Create pinned `requirements.txt` and dedicated `.venv` (`Phase 1`). |
| ENG-01 | Project root | Zero automated tests (`pytest`), zero evaluation cases, no startup env validation, no logging/metrics. | Impossible to verify correctness, regressions, or security. | Build `tests/` + 200-case `evaluation/` framework (`Phase 2`, expanded through `Phase 10`). |
