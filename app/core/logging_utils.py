"""Structured logging with automatic secret redaction."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

from app.core.config import get_settings

SECRET_PATTERNS = [
    re.compile(r"(gsk_[A-Za-z0-9_\-]{6,})"),
    re.compile(r"(sk-[A-Za-z0-9_\-]{6,})"),
    re.compile(r"(AIza[A-Za-z0-9_\-]{6,})"),
    re.compile(r"(ghp_[A-Za-z0-9_\-]{6,})"),
    re.compile(r"(?i)(api[_-]?key|password|token|secret)\s*[:=]\s*([^\s,;'\"]+)"),
]


def redact_secrets(text: str) -> str:
    """Mask API keys, tokens, and passwords in log messages."""
    if not text:
        return text
    masked = text
    for pattern in SECRET_PATTERNS:
        if pattern.groups == 2:
            masked = pattern.sub(r"\1=***REDACTED***", masked)
        else:
            masked = pattern.sub("***REDACTED***", masked)
    return masked


class RedactingFormatter(logging.Formatter):
    """Formatter that scrubs sensitive strings before emitting logs."""

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return redact_secrets(formatted)


def get_logger(name: str, log_file: Optional[Path] = None) -> logging.Logger:
    """Create or return a configured logger with secret redaction."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    formatter = RedactingFormatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    try:
        settings = get_settings()
        target_dir = Path(settings.log_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        file_path = log_file or (target_dir / "copilot.log")
        file_handler = logging.FileHandler(file_path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        pass

    logger.propagate = False
    return logger
