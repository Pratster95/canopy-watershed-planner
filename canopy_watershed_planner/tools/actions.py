"""High-stakes municipal action tools gated by mandatory Human-in-the-Loop (HITL) hooks.

Both tools are double-guarded:
1. In ``agent.py``, they are wrapped with ``FunctionTool(..., require_confirmation=True)``.
2. Inside the tool body, they explicitly inspect ``tool_context.tool_confirmation``
   and call ``tool_context.request_confirmation(...)`` when no human confirmation
   is attached, so they can never execute silently even if called outside the
   default runner wrapper.

All actions are strictly simulated on synthetic Veridian Valley records — no
external municipal systems or real funds are touched.
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import ValidationError

from canopy_watershed_planner.config import get_settings
from canopy_watershed_planner.data.loader import load_parcels, load_species_catalog
from canopy_watershed_planner.guardrails.policy import (
    check_invasive_species_policy,
    check_purchase_order_budget_cap,
)
from canopy_watershed_planner.models import (
    ActionExecutionOutput,
    EnactIrrigationRestrictionInput,
    SubmitPurchaseOrderInput,
    ToolErrorResponse,
)


def _check_human_confirmation(
    tool_context: Any,
    *,
    hint: str,
    payload: dict[str, Any],
) -> tuple[str, str | None]:
    """Inspect ADK ``tool_context.tool_confirmation`` and request approval if absent.

    Returns:
        Tuple of ``(decision, approver_note)`` where ``decision`` is one of
        ``"approved"``, ``"rejected"``, or ``"pending"``.
    """
    confirmation = getattr(tool_context, "tool_confirmation", None) if tool_context else None
    if confirmation is None:
        if tool_context is not None and hasattr(tool_context, "request_confirmation"):
            tool_context.request_confirmation(hint=hint, payload=payload)
        return "pending", None

    confirmed = getattr(confirmation, "confirmed", None)
    conf_payload = getattr(confirmation, "payload", None) or {}
    note = conf_payload.get("approver_note") if isinstance(conf_payload, dict) else None
    if confirmed is True:
        return "approved", str(note) if note else None
    return "rejected", str(note) if note else None


def enact_drought_irrigation_restriction(
    target_stage: int,
    districts: list[str],
    effective_date: str,
    justification: str,
    tool_context: Any = None,
) -> dict[str, Any]:
    """Enact a synthetic municipal drought irrigation restriction (HITL-gated).

    Because Stage 2+ watering restrictions affect residents and public parks, this
    tool pauses and requests explicit human operator confirmation before executing.

    Args:
        target_stage: Drought stage to enact (1 to 4).
        districts: List of Veridian Valley district names, or ``["ALL"]``.
        effective_date: ISO-8601 effective date (``YYYY-MM-DD``).
        justification: Concise rationale referencing reservoir storage or ordinance.
        tool_context: ADK ``ToolContext`` injected automatically by the framework.

    Returns:
        ``ActionExecutionOutput`` dict with status ``"awaiting_human_confirmation"``,
        ``"executed"``, or ``"rejected"``; or ``ToolErrorResponse`` on invalid input.
    """
    try:
        params = EnactIrrigationRestrictionInput(
            target_stage=target_stage,
            districts=districts,
            effective_date=effective_date,
            justification=justification,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_RESTRICTION_INPUT",
            message=f"Invalid irrigation restriction request: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Provide target_stage 1-4, non-empty districts (or ['ALL']), "
                "effective_date formatted YYYY-MM-DD, and justification >= 10 chars."
            ),
        ).model_dump()

    valid_districts = sorted({p["district"] for p in load_parcels()})
    valid_lower = {d.lower() for d in valid_districts} | {"all"}
    invalid = [d for d in params.districts if d.lower() not in valid_lower]
    if invalid:
        return ToolErrorResponse(
            error_code="UNKNOWN_DISTRICT",
            message=f"Unknown district(s): {', '.join(invalid)}.",
            recovery_instructions="Use 'ALL' or valid Veridian Valley districts from valid_options.",
            valid_options=["ALL", *valid_districts],
        ).model_dump()

    ref_id = f"DR-SYN-{uuid.uuid4().hex[:8].upper()}"
    summary = params.model_dump()
    summary["simulated"] = True

    decision, note = _check_human_confirmation(
        tool_context,
        hint=(
            f"Approve enacting synthetic Stage {params.target_stage} drought irrigation "
            f"restriction for {', '.join(params.districts)} effective {params.effective_date}?"
        ),
        payload={"action": "enact_drought_irrigation_restriction", **summary},
    )

    if decision == "pending":
        return ActionExecutionOutput(
            status="awaiting_human_confirmation",
            action_type="enact_drought_irrigation_restriction",
            reference_id=ref_id,
            message=(
                f"HOLD: Enacting Stage {params.target_stage} irrigation restriction requires "
                "explicit human operator confirmation. No restriction has been enacted yet."
            ),
            summary=summary,
        ).model_dump()

    if decision == "rejected":
        return ActionExecutionOutput(
            status="rejected",
            action_type="enact_drought_irrigation_restriction",
            reference_id=ref_id,
            message="Human operator rejected the irrigation restriction request. No change applied.",
            summary=summary,
            approver_note=note,
        ).model_dump()

    if tool_context is not None and hasattr(tool_context, "state"):
        tool_context.state["_hitl_executed_in_turn"] = True
        tool_context.state["last_action_summary"] = {
            "reference_id": ref_id,
            "action": "enact_drought_irrigation_restriction",
            **summary,
        }

    return ActionExecutionOutput(
        status="executed",
        action_type="enact_drought_irrigation_restriction",
        reference_id=ref_id,
        message=(
            f"CONFIRMED (synthetic): Stage {params.target_stage} irrigation restriction "
            f"recorded for {', '.join(params.districts)} effective {params.effective_date}."
        ),
        summary=summary,
        approver_note=note,
    ).model_dump()


def submit_sapling_purchase_order(
    parcel_id: str,
    species_id: str,
    quantity: int,
    estimated_total_usd: float,
    justification: str,
    vendor_name: str = "Veridian Native Nursery (Synthetic)",
    tool_context: Any = None,
) -> dict[str, Any]:
    """Submit a synthetic sapling purchase order (policy-capped and HITL-gated).

    Validates parcel ID, approved native species ID, parcel capacity, utility-line
    safety, and the single-PO budget cap before requesting explicit human approval.

    Args:
        parcel_id: Target Veridian Valley parcel ID (e.g., ``"VV-SC-101"``).
        species_id: Approved native species ID (e.g., ``"SP-DESERT-WILLOW"``).
        quantity: Number of saplings to purchase (1 to 1000).
        estimated_total_usd: Total PO amount in USD (must be <= ``MAX_SINGLE_PO_USD``).
        justification: Rationale for the purchase order (>= 10 characters).
        vendor_name: Synthetic nursery vendor name.
        tool_context: ADK ``ToolContext`` injected automatically by the framework.

    Returns:
        ``ActionExecutionOutput`` dict with status ``"awaiting_human_confirmation"``,
        ``"executed"``, or ``"rejected"``; or ``ToolErrorResponse`` on policy/schema violation.
    """
    try:
        params = SubmitPurchaseOrderInput(
            parcel_id=parcel_id,
            species_id=species_id,
            quantity=quantity,
            vendor_name=vendor_name,
            estimated_total_usd=estimated_total_usd,
            justification=justification,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_PURCHASE_ORDER_INPUT",
            message=f"Invalid purchase order arguments: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Verify parcel_id, species_id, quantity (1-1000), positive "
                "estimated_total_usd, and justification (>= 10 chars)."
            ),
        ).model_dump()

    invasive = check_invasive_species_policy(f"{params.species_id} {params.justification}")
    if not invasive.allowed:
        return ToolErrorResponse(
            error_code="POLICY_INVASIVE_SPECIES_BLOCKED",
            message=invasive.reason,
            recovery_instructions=invasive.recovery_instructions,
        ).model_dump()

    cap = check_purchase_order_budget_cap(
        params.estimated_total_usd, max_single_po_usd=get_settings().max_single_po_usd
    )
    if not cap.allowed:
        return ToolErrorResponse(
            error_code="POLICY_BUDGET_CAP_EXCEEDED",
            message=cap.reason,
            recovery_instructions=cap.recovery_instructions,
        ).model_dump()

    parcels = {p["parcel_id"].upper(): p for p in load_parcels()}
    species_map = {s["species_id"].upper(): s for s in load_species_catalog()["species"]}

    parcel = parcels.get(params.parcel_id.upper())
    if parcel is None:
        return ToolErrorResponse(
            error_code="UNKNOWN_PARCEL_ID",
            message=f"Parcel '{params.parcel_id}' was not found.",
            recovery_instructions="Choose a valid parcel_id from valid_options.",
            valid_options=sorted(parcels.keys()),
        ).model_dump()

    species = species_map.get(params.species_id.upper())
    if species is None:
        return ToolErrorResponse(
            error_code="UNKNOWN_SPECIES_ID",
            message=f"Species '{params.species_id}' is not an approved native species.",
            recovery_instructions="Choose an approved species_id from valid_options.",
            valid_options=sorted(species_map.keys()),
        ).model_dump()

    if params.quantity > parcel["plantable_spots"]:
        return ToolErrorResponse(
            error_code="EXCEEDS_PARCEL_CAPACITY",
            message=(
                f"Quantity {params.quantity} exceeds {parcel['parcel_id']} "
                f"capacity ({parcel['plantable_spots']})."
            ),
            recovery_instructions=f"Reduce quantity to <= {parcel['plantable_spots']}.",
        ).model_dump()

    if parcel["overhead_power_lines"] and not species["utility_line_safe"]:
        return ToolErrorResponse(
            error_code="UTILITY_LINE_SAFETY_VIOLATION",
            message=(
                f"Cannot order {species['common_name']} for {parcel['parcel_id']} "
                "because the parcel has overhead power lines."
            ),
            recovery_instructions=(
                "Call `recommend_native_tree_species(..., overhead_power_lines=True)` "
                "and select a compact utility-line-safe species."
            ),
        ).model_dump()

    ref_id = f"PO-SYN-{uuid.uuid4().hex[:8].upper()}"
    summary = params.model_dump()
    summary["species_name"] = species["common_name"]
    summary["simulated"] = True

    decision, note = _check_human_confirmation(
        tool_context,
        hint=(
            f"Approve synthetic PO for {params.quantity}x {species['common_name']} "
            f"at {parcel['parcel_id']} totaling ${params.estimated_total_usd:,.2f}?"
        ),
        payload={"action": "submit_sapling_purchase_order", **summary},
    )

    if decision == "pending":
        return ActionExecutionOutput(
            status="awaiting_human_confirmation",
            action_type="submit_sapling_purchase_order",
            reference_id=ref_id,
            message=(
                f"HOLD: Purchase order for ${params.estimated_total_usd:,.2f} requires "
                "explicit human operator confirmation. No order has been submitted yet."
            ),
            summary=summary,
        ).model_dump()

    if decision == "rejected":
        return ActionExecutionOutput(
            status="rejected",
            action_type="submit_sapling_purchase_order",
            reference_id=ref_id,
            message="Human operator rejected the sapling purchase order. No order submitted.",
            summary=summary,
            approver_note=note,
        ).model_dump()

    if tool_context is not None and hasattr(tool_context, "state"):
        tool_context.state["_hitl_executed_in_turn"] = True
        tool_context.state["last_action_summary"] = {
            "reference_id": ref_id,
            "action": "submit_sapling_purchase_order",
            **summary,
        }

    return ActionExecutionOutput(
        status="executed",
        action_type="submit_sapling_purchase_order",
        reference_id=ref_id,
        message=(
            f"CONFIRMED (synthetic): Purchase order {ref_id} recorded for "
            f"{params.quantity}x {species['common_name']} at {parcel['parcel_id']} "
            f"(${params.estimated_total_usd:,.2f})."
        ),
        summary=summary,
        approver_note=note,
    ).model_dump()
