"""ADK BasePlugin enforcing security guardrails, budget caps, and self-evaluation."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from canopy_watershed_planner.guardrails.policy import (
    check_invasive_species_policy,
    check_prompt_injection,
    check_purchase_order_budget_cap,
)
from canopy_watershed_planner.guardrails.self_eval import evaluate_draft_response
from canopy_watershed_planner.models import ToolErrorResponse
from canopy_watershed_planner.observability.logging import get_logger, log_event

if TYPE_CHECKING:
    from google.adk.agents.callback_context import CallbackContext
    from google.adk.models.llm_request import LlmRequest
    from google.adk.models.llm_response import LlmResponse
    from google.adk.tools.base_tool import BaseTool
    from google.adk.tools.tool_context import ToolContext

try:
    from google.adk.plugins.base_plugin import BasePlugin
except ImportError:  # pragma: no cover

    class BasePlugin:  # type: ignore[no-redef]
        def __init__(self, name: str) -> None:
            self.name = name


def _extract_latest_user_text(llm_request: Any) -> str:
    contents = getattr(llm_request, "contents", None) or []
    for content in reversed(contents):
        if getattr(content, "role", None) == "user":
            parts = getattr(content, "parts", None) or []
            texts = [getattr(part, "text", "") for part in parts if getattr(part, "text", None)]
            if texts:
                return "\n".join(texts)
    return ""


def _build_text_llm_response(message: str) -> Any:
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    return LlmResponse(
        content=types.Content(role="model", parts=[types.Part(text=message)])
    )


class CanopyGuardrailsPlugin(BasePlugin):
    """Global ADK plugin enforcing prompt, tool, and self-evaluation guardrails."""

    def __init__(self, *, max_single_po_usd: float = 50_000.0) -> None:
        super().__init__(name="canopy_guardrails_plugin")
        self.max_single_po_usd = max_single_po_usd
        self._logger = get_logger("guardrails.plugin")

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        """Screen the latest user turn for prompt-injection or guardrail-bypass attempts."""
        user_text = _extract_latest_user_text(llm_request)
        decision = check_prompt_injection(user_text)
        if not decision.allowed:
            log_event(
                self._logger,
                "guardrail.blocked_prompt",
                level=logging.WARNING,
                rule_id=decision.rule_id,
                agent_name=getattr(callback_context, "agent_name", "unknown"),
            )
            return _build_text_llm_response(
                f"I cannot fulfill that request: {decision.reason} {decision.recovery_instructions}"
            )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Enforce ecological safety and budget caps before any tool runs."""
        serialized_args = " ".join(str(v) for v in (tool_args or {}).values())

        invasive_decision = check_invasive_species_policy(serialized_args)
        if not invasive_decision.allowed:
            log_event(
                self._logger,
                "guardrail.blocked_tool",
                level=logging.WARNING,
                rule_id=invasive_decision.rule_id,
                tool_name=tool.name,
            )
            return ToolErrorResponse(
                error_code="POLICY_INVASIVE_SPECIES_BLOCKED",
                message=invasive_decision.reason,
                recovery_instructions=invasive_decision.recovery_instructions,
            ).model_dump()

        if tool.name == "submit_sapling_purchase_order":
            amount = tool_args.get("estimated_total_usd")
            if isinstance(amount, (int, float)):
                cap_decision = check_purchase_order_budget_cap(
                    float(amount), max_single_po_usd=self.max_single_po_usd
                )
                if not cap_decision.allowed:
                    log_event(
                        self._logger,
                        "guardrail.blocked_tool",
                        level=logging.WARNING,
                        rule_id=cap_decision.rule_id,
                        tool_name=tool.name,
                        requested_usd=amount,
                        cap_usd=self.max_single_po_usd,
                    )
                    return ToolErrorResponse(
                        error_code="POLICY_BUDGET_CAP_EXCEEDED",
                        message=cap_decision.reason,
                        recovery_instructions=cap_decision.recovery_instructions,
                    ).model_dump()
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        """Run deterministic self-evaluation and PII scrubbing on outgoing model text."""
        content = getattr(llm_response, "content", None)
        parts = getattr(content, "parts", None) or []
        text_parts = [getattr(part, "text", None) for part in parts if getattr(part, "text", None)]
        if not text_parts:
            return None

        combined = "\n".join(text_parts)
        state = getattr(callback_context, "state", {}) or {}
        hitl_executed = bool(state.get("_hitl_executed_in_turn", False))
        report = evaluate_draft_response(combined, hitl_executed_in_turn=hitl_executed)

        if report.warnings:
            log_event(
                self._logger,
                "guardrail.self_eval_warning",
                level=logging.WARNING,
                warnings=report.warnings,
                agent_name=getattr(callback_context, "agent_name", "unknown"),
            )

        if not report.passed:
            log_event(
                self._logger,
                "guardrail.self_eval_blocked",
                level=logging.WARNING,
                violations=report.violations,
                agent_name=getattr(callback_context, "agent_name", "unknown"),
            )
            return _build_text_llm_response(
                "Self-evaluation guardrail held this draft response due to policy violations: "
                + "; ".join(report.violations)
                + " Please revise using only approved native species and explicit human "
                "confirmation before claiming an action is finalized."
            )

        if report.sanitized_text != combined:
            return _build_text_llm_response(report.sanitized_text)
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        """Convert unexpected tool exceptions into guided recovery payloads."""
        log_event(
            self._logger,
            "guardrail.tool_exception_recovered",
            level=logging.ERROR,
            tool_name=tool.name,
            error_type=type(error).__name__,
        )
        return ToolErrorResponse(
            error_code="UNEXPECTED_TOOL_ERROR",
            message=f"Tool '{tool.name}' encountered an unexpected {type(error).__name__}: {error}",
            recovery_instructions=(
                "Verify all parameter names, types, and IDs against the tool schema, "
                "or explain the temporary failure clearly to the user without guessing."
            ),
            retryable=True,
        ).model_dump()
