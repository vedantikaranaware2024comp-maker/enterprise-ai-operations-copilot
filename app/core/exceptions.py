"""Custom domain exceptions for the Enterprise AI Operations Copilot."""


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
    """Raised when an external LLM provider fails or times out."""
