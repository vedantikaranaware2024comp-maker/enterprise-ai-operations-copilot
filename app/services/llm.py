"""Provider-agnostic LLM client with Groq error classification, backoff, and fallback."""

from __future__ import annotations

import json
import random
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

from app.core.config import Settings, get_settings
from app.core.exceptions import LLMProviderError
from app.core.logging_utils import get_logger, redact_secrets

logger = get_logger(__name__)

NON_RETRYABLE_STATUS_CODES = {400, 401, 403, 404, 422}
RETRYABLE_STATUS_CODES = {408, 409, 429, 500, 502, 503, 504}


@dataclass
class LLMResponse:
    """Standardized response envelope across LLM providers."""

    content: str
    provider: str
    model: str
    latency_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    is_fallback: bool = False
    fallback_reason: Optional[str] = None


def _extract_status_code(exc: Exception) -> Optional[int]:
    code = getattr(exc, "status_code", None)
    if isinstance(code, int):
        return code
    resp = getattr(exc, "response", None)
    if resp is not None:
        resp_code = getattr(resp, "status_code", None)
        if isinstance(resp_code, int):
            return resp_code
    match = re.search(r"\b(400|401|403|404|408|422|429|500|502|503|504)\b", str(exc))
    if match:
        return int(match.group(1))
    return None


def classify_groq_error(exc: Exception) -> Tuple[bool, Optional[int], str, str]:
    """Classify a Groq/HTTP exception into (retryable, status_code, category, sanitized_msg)."""
    status_code = _extract_status_code(exc)
    exc_name = type(exc).__name__.lower()
    raw_msg = redact_secrets(str(exc))
    low_msg = raw_msg.lower()

    if status_code == 401 or "authentication" in exc_name or "invalid api key" in low_msg:
        return (
            False,
            401,
            "auth_error",
            "Groq authentication failed (HTTP 401): check that GROQ_API_KEY in .env is valid and active.",
        )
    if status_code == 403 or "permissiondenied" in exc_name:
        return (
            False,
            403,
            "permission_error",
            "Groq access denied (HTTP 403): your API key or account tier lacks permission for this request.",
        )
    if (
        status_code == 404
        or "notfound" in exc_name
        or "model_not_found" in low_msg
        or "decommissioned" in low_msg
        or "does not exist" in low_msg
    ):
        return (
            False,
            404,
            "model_not_found",
            "Groq model not found or deprecated (HTTP 404): verify GROQ_MODEL in .env (recommended: openai/gpt-oss-120b).",
        )
    if status_code in {400, 422} or "badrequest" in exc_name or "unprocessable" in exc_name:
        return (
            False,
            status_code or 400,
            "bad_request",
            f"Groq rejected the request (HTTP {status_code or 400}): {raw_msg[:180]}",
        )
    if status_code == 429 or "ratelimit" in exc_name or "rate limit" in low_msg:
        return (
            True,
            429,
            "rate_limit",
            "Groq rate limit reached (HTTP 429). Please retry shortly.",
        )
    if (
        status_code == 408
        or isinstance(exc, TimeoutError)
        or "timeout" in exc_name
        or "timed out" in low_msg
    ):
        return (
            True,
            status_code or 408,
            "timeout",
            "Groq request timed out before completing.",
        )
    if (
        (status_code is not None and status_code >= 500)
        or "connection" in exc_name
        or "internalserver" in exc_name
        or isinstance(exc, ConnectionError)
    ):
        return (
            True,
            status_code or 503,
            "server_error",
            f"Groq service is temporarily unavailable (HTTP {status_code or 503}).",
        )

    return (
        False,
        status_code,
        "provider_error",
        f"Groq request failed ({type(exc).__name__}): {raw_msg[:180]}",
    )


class BaseLLMClient:
    """Abstract interface for chat generation."""

    provider_name: str = "base"
    model_name: str = "unknown"
    is_fallback: bool = False
    fallback_reason: Optional[str] = None

    def generate(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        raise NotImplementedError


class GroqLLMClient(BaseLLMClient):
    """Groq LLM client with HTTP error classification, jittered backoff, and timeout."""

    def __init__(self, settings: Settings) -> None:
        if not settings.has_valid_groq_key():
            raise LLMProviderError(
                "GROQ_API_KEY is missing or invalid. Configure it in .env.",
                status_code=401,
                retryable=False,
                category="auth_error",
            )
        if not (settings.groq_model or "").strip():
            raise LLMProviderError(
                "GROQ_MODEL is empty. Set GROQ_MODEL=openai/gpt-oss-120b in .env.",
                status_code=400,
                retryable=False,
                category="bad_request",
            )
        from langchain_groq import ChatGroq

        self.provider_name = "groq"
        self.model_name = settings.groq_model.strip()
        self.max_retries = max(0, int(settings.llm_max_retries))
        self.timeout_seconds = settings.llm_timeout_seconds
        self.is_fallback = False
        self.fallback_reason = None
        self._client = ChatGroq(
            model=self.model_name,
            temperature=settings.llm_temperature,
            api_key=settings.groq_api_key,
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
        )

    def generate(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        from langchain_core.messages import HumanMessage, SystemMessage

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]
        last_error: Optional[LLMProviderError] = None
        for attempt in range(self.max_retries + 1):
            start = time.perf_counter()
            try:
                result = self._client.invoke(messages)
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                usage = getattr(result, "usage_metadata", None) or {}
                if not usage and hasattr(result, "response_metadata"):
                    token_usage = result.response_metadata.get("token_usage", {})
                    usage = {
                        "input_tokens": token_usage.get("prompt_tokens", 0),
                        "output_tokens": token_usage.get("completion_tokens", 0),
                    }
                return LLMResponse(
                    content=str(result.content).strip(),
                    provider=self.provider_name,
                    model=self.model_name,
                    latency_ms=round(elapsed_ms, 2),
                    prompt_tokens=int(usage.get("input_tokens", 0) or 0),
                    completion_tokens=int(usage.get("output_tokens", 0) or 0),
                    is_fallback=False,
                )
            except Exception as exc:
                retryable, status_code, category, safe_msg = classify_groq_error(exc)
                last_error = LLMProviderError(
                    safe_msg,
                    status_code=status_code,
                    retryable=retryable,
                    category=category,
                )
                logger.warning(
                    "Groq call failed (attempt %d/%d, retryable=%s, status=%s, category=%s): %s",
                    attempt + 1,
                    self.max_retries + 1,
                    retryable,
                    status_code,
                    category,
                    safe_msg,
                )
                if not retryable or attempt >= self.max_retries:
                    raise last_error from exc
                backoff = 0.5 * (2**attempt) + random.uniform(0.05, 0.25)
                time.sleep(backoff)

        raise last_error or LLMProviderError("Groq request failed unexpectedly.")


class LocalFallbackLLMClient(BaseLLMClient):
    """Deterministic offline fallback used when no live API key is configured or explicitly disclosed."""

    def __init__(self, fallback_reason: str = "No live Groq API key configured") -> None:
        self.provider_name = "local-fallback"
        self.model_name = "deterministic-rules-v1"
        self.is_fallback = True
        self.fallback_reason = fallback_reason

    def generate(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        start = time.perf_counter()
        sys_low = system_prompt.lower()
        usr_low = user_prompt.lower()

        if "classify the user request" in sys_low or "return json with keys" in sys_low:
            content = self._route_fallback(usr_low)
        elif "verification" in sys_low and "json" in sys_low:
            content = json.dumps({"approved": True, "reason": "Verified in local fallback mode."})
        elif "retrieved document context" in sys_low or "context:" in usr_low:
            content = self._rag_fallback(user_prompt)
        elif "sql" in sys_low and "select" in sys_low:
            content = self._sql_fallback(usr_low, sys_low)
        else:
            content = (
                f"[Local Fallback Mode — {self.fallback_reason}] "
                "Deterministic tools completed the request based on stored data."
            )

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return LLMResponse(
            content=content,
            provider=self.provider_name,
            model=self.model_name,
            latency_ms=round(elapsed_ms, 2),
            prompt_tokens=max(1, len(user_prompt) // 4),
            completion_tokens=max(1, len(content) // 4),
            is_fallback=True,
            fallback_reason=self.fallback_reason,
        )

    @staticmethod
    def _route_fallback(query: str) -> str:
        def _has_any(words: list[str]) -> bool:
            return any(re.search(rf"\b{re.escape(w)}\b", query) for w in words)

        if _has_any([
            "bank balance", "weather", "bitcoin", "spotify", "youtube", "pizza",
            "flight", "poem", "cricket", "mars rover", "quantum", "translate",
        ]):
            intent = "ambiguous"
            sub_tasks: list[str] = ["ambiguous"]
        elif (
            _has_any(["policy", "leave policy", "rules"])
            and _has_any(["leave balance", "leave balances", "my leave", "remaining leave"])
        ):
            intent = "multi_step"
            sub_tasks = ["rag", "workflow"]
        elif _has_any([
            "leave request", "leave requests", "leave balance", "leave balances",
            "remaining leave", "apply leave", "apply for leave", "apply for casual",
            "apply for sick", "apply for earned", "request leave", "submit leave",
            "create leave", "create a leave", "submit a leave", "approve",
            "my leave status", "cancel leave",
        ]) or re.search(r"\b(?:apply|submit|create|request|cancel|check)\b.*\bleave\b", query):
            intent = "workflow"
            sub_tasks = ["workflow"]
        elif _has_any([
            "policy", "handbook", "guideline", "guidelines", "procedure", "document",
            "benefits", "pto", "conduct", "remote work",
            "sla", "sop", "expense", "reimbursable", "professional development",
            "maternity", "paternity",
        ]):
            intent = "rag"
            sub_tasks = ["rag"]
        elif _has_any([
            "trend", "chart", "analytics", "kpi", "distribution", "workload",
            "attrition rate", "summary", "compare", "breakdown", "utilization", "margin",
        ]):
            intent = "analytics"
            sub_tasks = ["analytics"]
        elif _has_any([
            "how many", "count", "list", "show", "average", "salary", "employees",
            "projects", "orders", "tickets", "inventory", "department", "departments",
            "who works", "revenue", "csat",
        ]):
            intent = "database"
            sub_tasks = ["database"]
        else:
            intent = "ambiguous"
            sub_tasks = ["ambiguous"]

        return json.dumps({
            "intent": intent,
            "sub_tasks": sub_tasks,
            "confidence": 0.75,
            "reason": "Rule-based fallback routing",
        })

    @staticmethod
    def _rag_fallback(user_prompt: str) -> str:
        marker = "Context:"
        if marker not in user_prompt:
            return "Insufficient evidence in the available documents to answer this question."
        context_part = user_prompt.split(marker, 1)[1].strip()
        if not context_part or context_part == "[]":
            return "I could not find relevant information in the authorized documents."
        lines = [ln.strip() for ln in context_part.splitlines() if ln.strip()]
        excerpt = " ".join(lines[:4])[:650]
        return f"[Local Fallback Summary] Based on the retrieved document passages:\n\n{excerpt}"

    @staticmethod
    def _sql_fallback(query: str, schema_prompt: str = "") -> str:
        has_employees = "employees(" in schema_prompt or not schema_prompt
        if ("attrition" in query or ("department" in query and "employee" in query)) and has_employees:
            return (
                "SELECT d.name AS department, COUNT(e.id) AS employee_count "
                "FROM employees e JOIN departments d ON e.department_id = d.id "
                "GROUP BY d.name ORDER BY employee_count DESC LIMIT 50"
            )
        if "department" in query:
            return "SELECT name, cost_center, annual_budget FROM departments ORDER BY name LIMIT 50"
        if "project" in query:
            return (
                "SELECT p.name AS project_name, p.status, COUNT(ep.employee_id) AS assigned_employees "
                "FROM projects p LEFT JOIN employee_projects ep ON p.id = ep.project_id "
                "GROUP BY p.id, p.name, p.status ORDER BY assigned_employees DESC LIMIT 50"
            )
        if "leave" in query:
            return (
                "SELECT status, COUNT(*) AS request_count, SUM(days) AS total_days "
                "FROM leave_requests GROUP BY status LIMIT 50"
            )
        if "ticket" in query or "customer" in query or "satisfaction" in query or "csat" in query:
            return (
                "SELECT ticket_type, ticket_priority, COUNT(*) AS ticket_count, "
                "ROUND(AVG(csat_score), 2) AS avg_csat "
                "FROM customer_tickets GROUP BY ticket_type, ticket_priority ORDER BY ticket_count DESC LIMIT 50"
            )
        if "revenue" in query or "profit" in query or "sales" in query or "order" in query or "finance" in query:
            return (
                "SELECT region, category, ROUND(SUM(sales), 2) AS total_sales, "
                "ROUND(SUM(profit), 2) AS total_profit "
                "FROM sales_orders GROUP BY region, category ORDER BY total_sales DESC LIMIT 50"
            )
        if "inventory" in query or "shipment" in query or "supply" in query or "operations" in query or "delivery" in query:
            return (
                "SELECT shipment_mode, product_group, COUNT(*) AS shipment_count, "
                "ROUND(AVG(delivery_delay_days), 2) AS avg_delay_days "
                "FROM supply_chain_shipments GROUP BY shipment_mode, product_group "
                "ORDER BY shipment_count DESC LIMIT 50"
            )
        if has_employees:
            return "SELECT id, full_name, job_role, status FROM employees LIMIT 25"
        return "SELECT project_code, name, status, overall_health FROM projects LIMIT 25"


class MockLLMClient(BaseLLMClient):
    """Deterministic mock LLM client for unit and integration tests."""

    def __init__(self, responder: Optional[Callable[[str, str], str]] = None) -> None:
        self.provider_name = "mock"
        self.model_name = "mock-test-llm"
        self.is_fallback = True
        self.fallback_reason = "Mock test client"
        self._responder = responder
        self.calls: list[Dict[str, str]] = []

    def generate(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        self.calls.append({"system_prompt": system_prompt, "user_prompt": user_prompt})
        if self._responder:
            content = self._responder(system_prompt, user_prompt)
        else:
            content = LocalFallbackLLMClient().generate(system_prompt, user_prompt).content
        return LLMResponse(
            content=content,
            provider=self.provider_name,
            model=self.model_name,
            latency_ms=1.0,
            prompt_tokens=10,
            completion_tokens=10,
            is_fallback=True,
            fallback_reason=self.fallback_reason,
        )


def get_llm_client(
    settings: Optional[Settings] = None,
    allow_fallback_on_error: bool = False,
) -> BaseLLMClient:
    """Factory returning the configured LLM client.

    Explicit LLM_PROVIDER=groq never silently substitutes a fallback client.
    """
    cfg = settings or get_settings()
    configured_mode = (cfg.llm_provider or "auto").strip().lower()
    provider = cfg.resolved_llm_provider()

    if provider == "invalid":
        raise LLMProviderError(
            f"Unsupported LLM_PROVIDER '{cfg.llm_provider}'. Allowed: auto, groq, fallback, mock.",
            status_code=400,
            retryable=False,
            category="bad_request",
        )
    if provider == "mock":
        return MockLLMClient()
    if provider == "groq":
        try:
            return GroqLLMClient(cfg)
        except LLMProviderError:
            if configured_mode == "groq" or not allow_fallback_on_error:
                raise
            logger.warning("Groq client init failed in auto mode; using disclosed fallback.")
            return LocalFallbackLLMClient(fallback_reason="Groq initialization failed")
        except Exception as exc:
            err = LLMProviderError(
                f"Failed to initialize Groq client: {redact_secrets(str(exc))}",
                retryable=False,
                category="provider_error",
            )
            if configured_mode == "groq" or not allow_fallback_on_error:
                raise err from exc
            logger.warning("Groq client init failed in auto mode; using disclosed fallback.")
            return LocalFallbackLLMClient(fallback_reason="Groq initialization failed")
    return LocalFallbackLLMClient()
