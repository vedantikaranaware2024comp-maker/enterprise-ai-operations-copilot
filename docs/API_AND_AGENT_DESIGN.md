# API, LLM Provider & Multi-Agent Design (`docs/API_AND_AGENT_DESIGN.md`)

## 1. Provider-Agnostic LLM Service (`app/services/llm.py`)
All LLM calls flow through `BaseLLMClient.generate(system_prompt, user_prompt) -> LLMResponse`:
- **`GroqLLMClient`**: Uses `langchain_groq.ChatGroq` targeting `openai/gpt-oss-120b` with `timeout=LLM_TIMEOUT_SECONDS`, immediate fast-fail on non-retryable HTTP `400/401/403/404/422` errors, and exponential backoff with jitter on transient `429/408/5xx` errors. Never exposes API keys in error messages.
- **`LocalFallbackLLMClient`**: Deterministic offline fallback activated when no live key is configured (`LLM_PROVIDER=auto` without key), `LLM_PROVIDER=fallback`, or explicitly disclosed during transient `auto`-mode runtime failures. Explicit `LLM_PROVIDER=groq` never silently falls back.
- **`MockLLMClient`**: Test double for fast offline Pytest runs (`LLM_PROVIDER=mock`).

---

## 2. LangGraph Multi-Agent Orchestrator (`app/agents/copilot_graph.py`)

```
START -> [supervisor] --(rag)-------> [rag] -------\
                      --(database)--> [database] --> [verification] --> [supervisor]
                      --(analytics)-> [analytics] ->/                        |
                      --(workflow)--> [workflow] --/                         v
                      --(ambiguous / blocked / done) ------------------> [finalize] -> END
```

### Agent Contracts
1. **Supervisor Agent (`supervisor_node`)**: Enforces `MAX_AGENT_STEPS` loop cap, runs prompt-injection pre-check, classifies intent (`rag`, `database`, `analytics`, `workflow`, `ambiguous`), coordinates multi-step sub-tasks, and handles retries cleanly.
2. **RAG Agent (`rag_node`)**: Queries `PersistentRAGPipeline` with `user.role` metadata filter, enforces hybrid semantic + lexical grounding, returns citations `[filename, p.X]`, or abstains cleanly.
3. **Database Agent (`database_node`)**: Supplies role-tailored allowlisted schema, obtains a candidate SQL `SELECT` query, validates & runs it through `execute_safe_sql()`, and returns structured rows + SQL transparency.
4. **Analytics Agent (`analytics_node`)**: Calls deterministic Pandas functions (`get_hr_analytics`, `get_project_analytics`, `get_financial_analytics`, `get_operations_analytics`, `get_customer_insights`, `get_executive_kpis`) scoped by RBAC.
5. **Workflow Agent (`workflow_node`)**: Reads leave balances/requests or submits new leave requests into `pending_approval` via LangGraph human-in-the-loop workflow. Never approves requests.
6. **Verification Agent (`verification_node`)**: Verifies citations exist in retrieved chunks, confirms SQL/analytics execution succeeded or failed cleanly, and asserts workflow requests never auto-approve.

---

## 3. Human-Approved Leave Workflow (`app/workflows/leave_workflow.py`)
`validate_and_create` -> `human_approval_gate` (`langgraph.types.interrupt`) -> `finalize_decision`:
- Computes deterministic SHA-256 `idempotency_key` (`employee_id + leave_type + start_date + end_date`) to prevent duplicate submissions.
- Validates date ordering, max 30-day span, overlapping active/pending dates, and remaining `LeaveBalance`.
- Enforces `approver.employee_id != request.employee_id` and manager department scoping on approval/rejection.
- Logs every submission, approval, rejection, and cancellation in `approval_records` and `audit_events`.
