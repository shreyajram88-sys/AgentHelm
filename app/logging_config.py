"""Structured JSON logging with an explicit allowlist of safe metadata fields."""

import json
import logging
from datetime import UTC, datetime
from typing import Any

_SAFE_FIELDS = (
    "provider",
    "model",
    "agent_name",
    "request_id",
    "duration_seconds",
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "retry_count",
    "wait_seconds",
    "rate_limit_wait_seconds",
    "status",
    "error_category",
    "provider_status",
    "provider_code",
    "error_type",
    "task_id",
)


class StructuredFormatter(logging.Formatter):
    """Serialize safe log fields without formatting exception or request payloads."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name in _SAFE_FIELDS:
            value = getattr(record, name, None)
            if value is not None:
                entry[name] = value
        return json.dumps(entry, ensure_ascii=True, default=str)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(StructuredFormatter())
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        handlers=[handler],
    )
