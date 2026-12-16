"""ADK BasePlugin for distributed tracing and Intent-vs-Outcome structured logging."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from canopy_watershed_planner.observability.logging import get_logger, log_event
from canopy_watershed_planner.observability.redaction import redact_structure
from canopy_watershed_planner.observability.tracing import get_tracer

if TYPE_CHECKING:
    from google.adk.agents import BaseAgent
    from google.adk.agents.callback_context import CallbackContext
    from google.adk.tools.base_tool import BaseTool
    from google.adk.tools.tool_context import ToolContext
    from google.genai import types

    from canopy_watershed_planner.memory.async_consolidation import AsyncMemoryConsolidator

try:
    from google.adk.plugins.base_plugin import BasePlugin
except ImportError:  # pragma: no cover - allows inspecting helper logic without ADK installed

    class BasePlugin:  # type: ignore[no-redef]
        def __init__(self, name: str) -> None:
            self.name = name


class ObservabilityPlugin(BasePlugin):
    """Records OpenTelemetry spans and explicit Intent vs. Outcome audit events.

    - ``before_tool_callback`` records the agent's *intended* tool invocation and
      scrubbed arguments before execution begins.
    - ``after_tool_callback`` records the *actual* outcome status, latency, and
      scrubbed response summary.
    - ``on_tool_error_callback`` records structured failure telemetry and attaches
      an exception event to the active span.
    - ``after_agent_callback`` optionally dispatches non-blocking background
      memory consolidation when the root coordinator completes a turn.
    """

    def __init__(
        self,
        *,
        memory_consolidator: AsyncMemoryConsolidator | None = None,
        root_agent_name: str = "canopy_watershed_coordinator",
    ) -> None:
        super().__init__(name="canopy_observability_plugin")
        self._logger = get_logger("observability.plugin")
        self._tracer = get_tracer("canopy_watershed_planner.plugin")
        self._memory_consolidator = memory_consolidator
        self._root_agent_name = root_agent_name
        self._tool_starts: dict[str, tuple[float, trace.Span, Any]] = {}
        self._agent_starts: dict[str, tuple[float, trace.Span, Any]] = {}

    @staticmethod
    def _context_key(prefix: str, context: Any, name: str) -> str:
        invocation_id = getattr(context, "invocation_id", "unknown")
        return f"{prefix}:{invocation_id}:{name}"

    @staticmethod
    def _session_id(context: Any) -> str:
        session = getattr(context, "session", None)
        if session is not None:
            return str(getattr(session, "id", "unknown"))
        return str(getattr(context, "session_id", "unknown"))

    async def before_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        key = self._context_key("agent", callback_context, agent.name)
        span = self._tracer.start_span(
            f"agent.{agent.name}",
            attributes={
                "agent.name": agent.name,
                "agent.session_id": self._session_id(callback_context),
                "agent.invocation_id": str(getattr(callback_context, "invocation_id", "")),
            },
        )
        token = otel_context.attach(trace.set_span_in_context(span))
        self._agent_starts[key] = (time.perf_counter(), span, token)
        log_event(
            self._logger,
            "agent.started",
            agent_name=agent.name,
            session_id=self._session_id(callback_context),
        )
        return None

    async def after_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        key = self._context_key("agent", callback_context, agent.name)
        started = self._agent_starts.pop(key, None)
        latency_ms = round((time.perf_counter() - started[0]) * 1000.0, 2) if started else None

        log_event(
            self._logger,
            "agent.completed",
            agent_name=agent.name,
            session_id=self._session_id(callback_context),
            latency_ms=latency_ms,
        )

        # Schedule non-blocking background memory consolidation on root turn end.
        if self._memory_consolidator is not None and agent.name == self._root_agent_name:
            state = dict(getattr(callback_context, "state", {}) or {})
            session_id = self._session_id(callback_context)
            self._memory_consolidator.schedule_consolidation(
                session_id=session_id,
                state_snapshot=redact_structure(state),
            )

        if started:
            _t0, span, token = started
            span.set_status(Status(StatusCode.OK))
            span.end()
            otel_context.detach(token)
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        key = self._context_key("tool", tool_context, tool.name)
        scrubbed_args = redact_structure(tool_args)
        span = self._tracer.start_span(
            f"tool.{tool.name}",
            attributes={
                "tool.name": tool.name,
                "agent.name": str(getattr(tool_context, "agent_name", "")),
                "agent.session_id": self._session_id(tool_context),
                "audit.phase": "intent",
            },
        )
        token = otel_context.attach(trace.set_span_in_context(span))
        self._tool_starts[key] = (time.perf_counter(), span, token)

        log_event(
            self._logger,
            "tool.intent",
            phase="intent",
            agent_name=getattr(tool_context, "agent_name", "unknown"),
            session_id=self._session_id(tool_context),
            tool_name=tool.name,
            intended_args=scrubbed_args,
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        key = self._context_key("tool", tool_context, tool.name)
        started = self._tool_starts.pop(key, None)
        latency_ms = round((time.perf_counter() - started[0]) * 1000.0, 2) if started else None

        scrubbed_result = redact_structure(result)
        outcome_status = (
            scrubbed_result.get("status", "ok") if isinstance(scrubbed_result, dict) else "ok"
        )

        log_event(
            self._logger,
            "tool.outcome",
            phase="outcome",
            agent_name=getattr(tool_context, "agent_name", "unknown"),
            session_id=self._session_id(tool_context),
            tool_name=tool.name,
            intended_args=redact_structure(tool_args),
            outcome_status=outcome_status,
            latency_ms=latency_ms,
        )

        if started:
            _t0, span, token = started
            span.set_attribute("audit.phase", "outcome")
            span.set_attribute("tool.outcome_status", str(outcome_status))
            if latency_ms is not None:
                span.set_attribute("tool.latency_ms", latency_ms)
            if outcome_status == "error":
                span.set_status(Status(StatusCode.ERROR, str(scrubbed_result.get("error_code", ""))))
            else:
                span.set_status(Status(StatusCode.OK))
            span.end()
            otel_context.detach(token)
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        key = self._context_key("tool", tool_context, tool.name)
        started = self._tool_starts.pop(key, None)
        latency_ms = round((time.perf_counter() - started[0]) * 1000.0, 2) if started else None

        log_event(
            self._logger,
            "tool.outcome_error",
            level=logging.ERROR,
            phase="outcome",
            agent_name=getattr(tool_context, "agent_name", "unknown"),
            session_id=self._session_id(tool_context),
            tool_name=tool.name,
            intended_args=redact_structure(tool_args),
            outcome_status="exception",
            error_type=type(error).__name__,
            error_message=str(error),
            latency_ms=latency_ms,
        )

        if started:
            _t0, span, token = started
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, str(error)))
            span.end()
            otel_context.detach(token)
        return None
