"""Structured JSON logging with OpenTelemetry trace correlation and PII scrubbing."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from canopy_watershed_planner.observability.redaction import redact_structure, redact_text
from canopy_watershed_planner.observability.tracing import get_current_trace_context


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with automatic PII redaction."""

    def format(self, record: logging.LogRecord) -> str:
        trace_ctx = get_current_trace_context()
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
            "trace_id": trace_ctx["trace_id"],
            "span_id": trace_ctx["span_id"],
        }

        event_data = getattr(record, "event_data", None)
        if isinstance(event_data, dict):
            payload.update(redact_structure(event_data))

        if record.exc_info and record.exc_info[0] is not None:
            payload["exception"] = redact_text(self.formatException(record.exc_info))

        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(*, level: str = "INFO", log_format: str = "json") -> logging.Logger:
    """Configure the root ``canopy_watershed_planner`` logger."""
    logger = logging.getLogger("canopy_watershed_planner")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()
    logger.propagate = False

    handler = logging.StreamHandler(sys.stderr)
    if log_format == "json":
        handler.setFormatter(StructuredJsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))

    logger.addHandler(handler)
    return logger


def get_logger(name: str = "canopy_watershed_planner") -> logging.Logger:
    """Return a child logger under the application namespace."""
    if not name.startswith("canopy_watershed_planner"):
        name = f"canopy_watershed_planner.{name}"
    return logging.getLogger(name)


def log_event(
    logger: logging.Logger,
    event_name: str,
    *,
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    """Emit a structured, PII-redacted JSON log event."""
    event_data = {"event": event_name, **fields}
    logger.log(level, event_name, extra={"event_data": event_data})
