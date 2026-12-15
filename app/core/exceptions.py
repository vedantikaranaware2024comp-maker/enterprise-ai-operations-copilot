"""Custom domain exceptions for the Enterprise AI Operations Copilot."""

from __future__ import annotations

from typing import Optional


class CopilotError(Exception):
    """Base application error."""


class ConfigurationError(CopilotError):
    """Raised when required configuration or credentials are missing/invalid."""


class AuthenticationError(CopilotError):
    """Raised on failed authentication or invalid session."""


class AuthorizationError(CopilotError):
    """Raised when a user lacks permission for an operation or resource."""


class SQLValidationError(CopilotError):
    """Raised when a generated or user SQL query violates security rules."""


class WorkflowError(CopilotError):
    """Raised on invalid workflow state transitions or duplicate submissions."""


class LLMProviderError(CopilotError):
    """Raised when an external LLM provider fails, times out, or is misconfigured."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        retryable: bool = False,
        category: str = "provider_error",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable
        self.category = category
