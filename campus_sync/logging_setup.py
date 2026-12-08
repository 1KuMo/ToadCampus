"""Console + rotating-file logging with secret redaction."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Iterable

SENSITIVE_QUERY_RE = re.compile(
    r"([?&](?:token|key|auth|sig|signature|password|pass|session|sesskey|code)=)[^&\s]+",
    re.IGNORECASE,
)
BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)


def redact(value: str, secrets: Iterable[str]) -> str:
    text = value
    for secret in sorted((item for item in secrets if item), key=len, reverse=True):
        if len(secret) >= 4:
            text = text.replace(secret, "***REDACTED***")
    text = SENSITIVE_QUERY_RE.sub(r"\1***REDACTED***", text)
    text = BEARER_RE.sub(r"\1***REDACTED***", text)
    return text


class RedactionFilter(logging.Filter):
    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        self.secrets = [item for item in secrets if item]

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - defensive
            return True
        cleaned = redact(message, self.secrets)
        if cleaned != message:
            record.msg = cleaned
            record.args = ()
        return True


class RedactingFormatter(logging.Formatter):
    """Redact the fully formatted record, including exception tracebacks."""

    def __init__(self, *args, secrets: Iterable[str], **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.secrets = [item for item in secrets if item]

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record), self.secrets)


def setup_logging(level: str, log_file: Path, secrets: Iterable[str]) -> logging.Logger:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    logger = logging.getLogger("campus_sync")
    logger.setLevel(numeric_level)
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = RedactingFormatter(
        fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        secrets=secrets,
    )
    redaction = RedactionFilter(secrets)

    console = logging.StreamHandler()
    console.setLevel(numeric_level)
    console.setFormatter(formatter)
    console.addFilter(redaction)

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redaction)

    logger.addHandler(console)
    logger.addHandler(file_handler)

    # Avoid noisy third-party debug output even when campus-sync is at DEBUG.
    for name in ("urllib3", "asyncio", "playwright"):
        logging.getLogger(name).setLevel(logging.WARNING)

    return logger
