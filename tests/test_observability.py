"""Tests for structured JSON logging, intent-vs-outcome capture, and OpenTelemetry spans."""

from __future__ import annotations

import io
import json
import logging
from dataclasses import dataclass

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from canopy_watershed_planner.observability.logging import StructuredJsonFormatter, get_logger
from canopy_watershed_planner.observability.plugin import ObservabilityPlugin
from canopy_watershed_planner.observability.tracing import configure_tracing
from tests.conftest import FakeToolContext


@dataclass
class _FakeTool:
    name: str


@pytest.mark.asyncio
async def test_observability_plugin_emits_json_intent_outcome_and_otel_spans() -> None:
    exporter = InMemorySpanExporter()
    configure_tracing(custom_exporter=exporter, force=True)

    stream = io.StringIO()
    logger = get_logger("observability.plugin")
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = logging.StreamHandler(stream)
    handler.setFormatter(StructuredJsonFormatter())
    logger.addHandler(handler)

    plugin = ObservabilityPlugin()
    ctx = FakeToolContext()
    tool = _FakeTool("lookup_resident_rebate_application")

    await plugin.before_tool_callback(
        tool=tool,  # type: ignore[arg-type]
        tool_args={"application_id": "REB-2026-0001", "note": "email demo@example.com"},
        tool_context=ctx,  # type: ignore[arg-type]
    )
    await plugin.after_tool_callback(
        tool=tool,  # type: ignore[arg-type]
        tool_args={"application_id": "REB-2026-0001"},
        tool_context=ctx,  # type: ignore[arg-type]
        result={"status": "ok", "application_id": "REB-2026-0001"},
    )

    lines = [line for line in stream.getvalue().splitlines() if line.strip()]
    assert len(lines) == 2
    intent_log = json.loads(lines[0])
    outcome_log = json.loads(lines[1])

    assert intent_log["event"] == "tool.intent"
    assert intent_log["phase"] == "intent"
    assert intent_log["trace_id"] is not None
    assert "demo@example.com" not in json.dumps(intent_log)

    assert outcome_log["event"] == "tool.outcome"
    assert outcome_log["phase"] == "outcome"
    assert outcome_log["outcome_status"] == "ok"
    assert outcome_log["trace_id"] == intent_log["trace_id"]
    assert outcome_log["latency_ms"] is not None

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].name == "tool.lookup_resident_rebate_application"
    assert spans[0].attributes is not None
    assert spans[0].attributes["tool.outcome_status"] == "ok"
