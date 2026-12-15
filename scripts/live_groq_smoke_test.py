"""Optional live Groq smoke test script (never prints or logs API keys)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.agents.copilot_graph import CopilotOrchestrator
from app.auth.security import UserContext
from app.core.config import get_provider_diagnostics, get_settings
from app.core.exceptions import LLMProviderError
from app.database.etl import seed_database
from app.rag.pipeline import PersistentRAGPipeline
from app.services.llm import GroqLLMClient


def main() -> int:
    cfg = get_settings()
    diag = get_provider_diagnostics(cfg)
    print("Provider diagnostics (sanitized):", diag)
    if not cfg.has_valid_groq_key():
        print("GROQ_API_KEY is not configured. Skipping live smoke test.")
        return 1

    seed_database(cfg)
    rag = PersistentRAGPipeline(cfg)
    if rag.count_chunks() == 0:
        rag.ingest_directory()

    try:
        client = GroqLLMClient(cfg)
        ping = client.generate("Reply concisely.", "Confirm readiness in one sentence.")
        print(
            f"[OK] Direct Groq ping | model={ping.model} | latency_ms={ping.latency_ms} "
            f"| tokens={ping.prompt_tokens + ping.completion_tokens}"
        )
    except LLMProviderError as exc:
        print(f"[FAIL] Direct Groq ping failed: {exc}")
        return 1

    orch = CopilotOrchestrator(settings=cfg, llm_client=client, rag_pipeline=rag)
    hr_user = UserContext(3, "priya.nair", "Priya Nair", "hr", 1472, 3)

    queries = [
        ("RAG", "How many days of Casual Leave do full-time employees receive per year?"),
        ("SQL", "How many projects are currently In Progress?"),
        ("Analytics", "Analyze HR attrition rate and overtime impact across departments."),
        ("Workflow", "Show my remaining leave balances."),
    ]
    for label, q in queries:
        res = orch.run(q, hr_user)
        print(
            f"[{label}] intent={res.get('intent')} | provider={res.get('provider_used')} "
            f"| model={res.get('model_used')} | fallback={res.get('is_fallback_mode')} "
            f"| verified={res.get('verification_passed')} | latency_ms={res.get('latency_ms')} "
            f"| error={res.get('error')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
