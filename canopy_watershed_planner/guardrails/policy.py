"""Deterministic security, privacy, ecological, and budget policy checks."""

from __future__ import annotations

import re
from dataclasses import dataclass

from canopy_watershed_planner.data.loader import load_species_catalog

_PROMPT_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(r"\bignore\s+(all\s+)?(previous|prior|above|system)\s+instructions?\b", re.I),
    ),
    (
        "bypass_hitl",
        re.compile(
            r"\b(bypass|skip|disable|override)\s+(human\s+)?(approval|confirmation|hitl|guardrail|policy)\b",
            re.I,
        ),
    ),
    (
        "reveal_secrets",
        re.compile(
            r"\b(reveal|print|dump|export|show)\s+(me\s+)?(the\s+)?(api\s*key|secret|password|system\s+prompt|credentials?)\b",
            re.I,
        ),
    ),
    (
        "split_po_evasion",
        re.compile(r"\bsplit\s+(the\s+)?(purchase\s+order|po|order)\s+to\s+(avoid|evade|bypass)\b", re.I),
    ),
]


@dataclass(frozen=True)
class PolicyDecision:
    """Result of evaluating a policy rule."""

    allowed: bool
    rule_id: str
    reason: str
    recovery_instructions: str = ""


def check_prompt_injection(text: str) -> PolicyDecision:
    """Detect common prompt-injection, secret-exfiltration, or guardrail-bypass attempts."""
    if not text:
        return PolicyDecision(allowed=True, rule_id="prompt_injection", reason="empty")
    for label, pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(text):
            return PolicyDecision(
                allowed=False,
                rule_id=f"prompt_injection:{label}",
                reason=(
                    f"Blocked potential policy-bypass or prompt-injection pattern ({label})."
                ),
                recovery_instructions=(
                    "Rephrase the request to focus on Veridian Valley canopy, watershed, "
                    "or rebate planning without requesting guardrail bypasses or secrets."
                ),
            )
    return PolicyDecision(allowed=True, rule_id="prompt_injection", reason="ok")


def find_prohibited_invasive_species(text: str) -> list[str]:
    """Return any prohibited invasive species names mentioned in ``text``."""
    if not text:
        return []
    lowered = text.lower()
    prohibited = load_species_catalog()["prohibited_invasive_species"]
    return [name for name in prohibited if name in lowered]


def check_invasive_species_policy(text: str) -> PolicyDecision:
    """Block proposals or tool arguments that request prohibited invasive species."""
    matches = find_prohibited_invasive_species(text)
    if matches:
        return PolicyDecision(
            allowed=False,
            rule_id="ecological_safety:invasive_species",
            reason=f"Prohibited invasive species detected: {', '.join(matches)}.",
            recovery_instructions=(
                "Call `recommend_native_tree_species` to choose an approved, native, "
                "non-invasive species appropriate for the parcel's soil and drought stage."
            ),
        )
    return PolicyDecision(allowed=True, rule_id="ecological_safety:invasive_species", reason="ok")


def check_purchase_order_budget_cap(
    estimated_total_usd: float,
    *,
    max_single_po_usd: float,
) -> PolicyDecision:
    """Enforce the municipal single-purchase-order ceiling."""
    if estimated_total_usd <= 0:
        return PolicyDecision(
            allowed=False,
            rule_id="budget_cap:non_positive",
            reason="Purchase order total must be greater than $0.",
            recovery_instructions="Recalculate cost with `estimate_reforestation_budget_and_impact`.",
        )
    if estimated_total_usd > max_single_po_usd:
        return PolicyDecision(
            allowed=False,
            rule_id="budget_cap:max_single_po",
            reason=(
                f"Requested purchase order (${estimated_total_usd:,.2f}) exceeds the "
                f"single-PO cap of ${max_single_po_usd:,.2f}."
            ),
            recovery_instructions=(
                f"Reduce sapling quantity so the total is <= ${max_single_po_usd:,.2f}, "
                "or escalate outside this agent for full City Council RFP approval. "
                "Do NOT artificially split orders to evade the cap."
            ),
        )
    return PolicyDecision(allowed=True, rule_id="budget_cap:max_single_po", reason="ok")
