"""Structured JSON logging with sensitive-data redaction.

Rules (docs/04-security-governance.md):
* never log raw document content,
* mask secrets and common personal identifiers that slip into messages.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)

# Keys whose values are never emitted.
SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "token",
    "access_token",
    "id_token",
    "authorization",
    "api_key",
    "key_hash",
    "secret",
    "client_secret",
    "cookie",
    "code",
    "text",
    "content",
    "page_text",
    "value",
    "raw_value",
    "final_value",
    "source_text",
}

_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}\s?[A-Z0-9]{1,4}\b"), "[iban]"),
    # Our own ids (UUIDs) are kept: about 1 in 140 has a group of digits that looks like a personal
    # number, and with it masked, the log lines of that run or document can't be found by its id.
    (re.compile(r"\b([0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})\b|\b\d{6,8}[-+]?\d{4}\b"),
     lambda m: m[1] or "[personal-id]"),
    (re.compile(r"(?i)bearer\s+[a-z0-9._+/=-]+"), "Bearer [redacted]"),
    (re.compile(r"(?i)basic\s+[a-z0-9+/=]{8,}"), "Basic [redacted]"),
    (re.compile(r"\bak_[0-9a-f]{8}\.[A-Za-z0-9_-]+"), "[api-key]"),
]

_STD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {"message"}


def mask(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _scrub(value: Any, key: str | None = None) -> Any:
    if key is not None and key.lower() in SENSITIVE_KEYS:
        return "[redacted]"
    if isinstance(value, dict):
        return {k: _scrub(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_scrub(v) for v in value]
    if isinstance(value, str):
        return mask(value)
    return value


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "service": self.service,
            "msg": mask(record.getMessage()),
        }
        rid = request_id_var.get()
        if rid:
            payload["request_id"] = rid
        for key, value in record.__dict__.items():
            if key not in _STD_ATTRS and not key.startswith("_"):
                payload[key] = _scrub(value, key)
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            payload["exc"] = mask(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(service: str, level: str = "INFO") -> None:
    # sys.__stdout__, the process's own stream, even where a library has replaced sys.stdout
    # (Celery did, with a proxy that fed back into logging and dropped our records).
    handler = logging.StreamHandler(sys.__stdout__)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for noisy in ("botocore", "boto3", "urllib3", "s3transfer"):
        logging.getLogger(noisy).setLevel("WARNING")
    # Access logs are emitted by our own middleware with request ids.
    logging.getLogger("uvicorn.access").disabled = True
