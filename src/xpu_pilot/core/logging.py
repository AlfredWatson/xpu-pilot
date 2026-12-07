"""Redacting rotating logger for application audit and pipeline task logs."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(password|passwd|token|secret|api[_-]?key|authorization)\s*[:=]\s*([^\s'\"`]+)"),
    re.compile(r"(?i)(Bearer\s+)([A-Za-z0-9._\-]+)"),
    re.compile(r"(https?://[^:\s/]+:)([^@\s/]+)(@)"),
)


class SecretRedactor:
    """Thread-safe secret redactor supporting both regex patterns and explicit registered secrets."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._secrets: set[str] = set()

    def register(self, value: str | None) -> None:
        """Register a literal secret string so it is always masked in logs."""
        if value and len(value) >= 3:
            with self._lock:
                self._secrets.add(value)

    def redact(self, text: str) -> str:
        """Return text with all registered secrets and credential patterns masked."""
        result = text
        with self._lock:
            secrets = sorted(self._secrets, key=len, reverse=True)
        for sec in secrets:
            if sec in result:
                result = result.replace(sec, "***")
        result = _SECRET_PATTERNS[0].sub(r"\1=***", result)
        result = _SECRET_PATTERNS[1].sub(r"\1***", result)
        result = _SECRET_PATTERNS[2].sub(r"\1***\3", result)
        return result


_GLOBAL_REDACTOR = SecretRedactor()


def get_redactor() -> SecretRedactor:
    """Return the process-wide SecretRedactor instance."""
    return _GLOBAL_REDACTOR


class RedactingFilter(logging.Filter):
    """Logging filter that masks sensitive values in log records."""

    def __init__(self, redactor: SecretRedactor) -> None:
        super().__init__()
        self._redactor = redactor

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        record.msg = self._redactor.redact(msg)
        record.args = ()
        return True


def setup_app_logger(log_file: Path, level: int = logging.INFO) -> logging.Logger:
    """Configure the rotating application audit logger."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("xpu_pilot")
    logger.setLevel(level)
    logger.propagate = False

    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()

    handler = RotatingFileHandler(
        filename=str(log_file),
        maxBytes=20 * 1024 * 1024,
        backupCount=10,
        encoding="utf-8",
    )
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(formatter)
    handler.addFilter(RedactingFilter(_GLOBAL_REDACTOR))
    logger.addHandler(handler)
    return logger


def create_task_file_logger(task_log_file: Path) -> tuple[logging.Logger, logging.Handler]:
    """Create a dedicated file logger for a single background pipeline task."""
    task_log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"xpu_pilot.task.{task_log_file.stem}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = logging.FileHandler(str(task_log_file), encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    )
    handler.addFilter(RedactingFilter(_GLOBAL_REDACTOR))
    logger.addHandler(handler)
    return logger, handler
