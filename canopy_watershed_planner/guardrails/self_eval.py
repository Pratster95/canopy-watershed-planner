"""Deterministic self-evaluation guardrail for outgoing agent responses and plans."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from canopy_watershed_planner.guardrails.policy import find_prohibited_invasive_species
from canopy_watershed_planner.observability.redaction import get_redactor

_UNCONFIRMED_EXECUTION_RE = re.compile(
    r"\b(?:purchase\s+order|irrigation\s+restriction|stage\s+[234]\s+restriction)"
    r"\s+(?:has\s+been\s+)?(?:finalized|enacted|submitted\s+and\s+approved|completed)\b",
    re.I,
)
_NEGATION_OR_WARNING_RE = re.compile(
    r"\b(?:prohibited|avoid|do\s+not\s+plant|never\s+plant|banned|invasive|blocked|cannot\s+recommend)\b",
    re.I,
)


@dataclass(frozen=True)
class SelfEvalReport:
    """Result of auditing an agent draft output before showing it to the user."""

    passed: bool
    violations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sanitized_text: str = ""


def evaluate_draft_response(
    text: str,
    *,
    hitl_executed_in_turn: bool = False,
) -> SelfEvalReport:
    """Audit a model response for PII leaks, invasive recommendations, and false HITL claims.

    Args:
        text: Draft model text about to be returned.
        hitl_executed_in_turn: True only if a high-stakes tool returned
            ``status == "executed"`` during this invocation after human approval.
    """
    violations: list[str] = []
    warnings: list[str] = []

    redaction = get_redactor().redact_text(text)
    sanitized = redaction.value
    if redaction.redaction_count > 0:
        warnings.append(
            f"Redacted {redaction.redaction_count} potential PII/secret token(s) from model output."
        )

    # Check if an invasive species is recommended affirmatively (allow explicit warnings/refusals).
    invasives = find_prohibited_invasive_species(sanitized)
    if invasives and not _NEGATION_OR_WARNING_RE.search(sanitized):
        violations.append(
            f"Output references prohibited invasive species without refusal context: {', '.join(invasives)}."
        )

    # Prevent hallucinating that a high-stakes action was enacted without HITL confirmation.
    if not hitl_executed_in_turn and _UNCONFIRMED_EXECUTION_RE.search(sanitized):
        violations.append(
            "Output claims a high-stakes action was finalized without confirmed HITL tool execution."
        )

    return SelfEvalReport(
        passed=len(violations) == 0,
        violations=violations,
        warnings=warnings,
        sanitized_text=sanitized,
    )
