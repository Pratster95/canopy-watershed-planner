"""Tests for Human-in-the-Loop (HITL) gated municipal action tools."""

from __future__ import annotations

from canopy_watershed_planner.tools.actions import (
    enact_drought_irrigation_restriction,
    submit_sapling_purchase_order,
)
from tests.conftest import FakeToolConfirmation, FakeToolContext


def test_irrigation_restriction_pending_then_approved_then_rejected() -> None:
    ctx_pending = FakeToolContext()
    pending = enact_drought_irrigation_restriction(
        target_stage=3,
        districts=["Suncrest"],
        effective_date="2026-08-01",
        justification="Synthetic drought forecast triggers Stage 3 warning.",
        tool_context=ctx_pending,
    )
    assert pending["status"] == "awaiting_human_confirmation"
    assert len(ctx_pending.confirmation_requests) == 1
    assert "_hitl_executed_in_turn" not in ctx_pending.state

    ctx_approved = FakeToolContext(
        tool_confirmation=FakeToolConfirmation(
            confirmed=True, payload={"approver_note": "Approved by synthetic water director."}
        )
    )
    approved = enact_drought_irrigation_restriction(
        target_stage=3,
        districts=["Suncrest"],
        effective_date="2026-08-01",
        justification="Synthetic drought forecast triggers Stage 3 warning.",
        tool_context=ctx_approved,
    )
    assert approved["status"] == "executed"
    assert approved["approver_note"] == "Approved by synthetic water director."
    assert ctx_approved.state["_hitl_executed_in_turn"] is True

    ctx_rejected = FakeToolContext(
        tool_confirmation=FakeToolConfirmation(
            confirmed=False, payload={"approver_note": "Wait for Friday gauge reading."}
        )
    )
    rejected = enact_drought_irrigation_restriction(
        target_stage=3,
        districts=["Suncrest"],
        effective_date="2026-08-01",
        justification="Synthetic drought forecast triggers Stage 3 warning.",
        tool_context=ctx_rejected,
    )
    assert rejected["status"] == "rejected"
    assert rejected["approver_note"] == "Wait for Friday gauge reading."


def test_purchase_order_enforces_cap_utility_safety_and_hitl() -> None:
    over_cap = submit_sapling_purchase_order(
        parcel_id="VV-MF-202",
        species_id="SP-BLUE-PALO-VERDE",
        quantity=200,
        estimated_total_usd=75_000.0,
        justification="Synthetic purchase order exceeding cap.",
    )
    assert over_cap["status"] == "error"
    assert over_cap["error_code"] == "POLICY_BUDGET_CAP_EXCEEDED"

    unsafe_tree = submit_sapling_purchase_order(
        parcel_id="VV-SC-101",
        species_id="SP-VALLEY-OAK",
        quantity=20,
        estimated_total_usd=5_500.0,
        justification="Synthetic test under overhead power lines.",
    )
    assert unsafe_tree["status"] == "error"
    assert unsafe_tree["error_code"] == "UTILITY_LINE_SAFETY_VIOLATION"

    ctx = FakeToolContext()
    pending = submit_sapling_purchase_order(
        parcel_id="VV-SC-101",
        species_id="SP-DESERT-WILLOW",
        quantity=50,
        estimated_total_usd=11_250.0,
        justification="Synthetic Stage 2 equity-priority planting in Suncrest.",
        tool_context=ctx,
    )
    assert pending["status"] == "awaiting_human_confirmation"
    assert len(ctx.confirmation_requests) == 1

    ctx_ok = FakeToolContext(tool_confirmation=FakeToolConfirmation(confirmed=True))
    executed = submit_sapling_purchase_order(
        parcel_id="VV-SC-101",
        species_id="SP-DESERT-WILLOW",
        quantity=50,
        estimated_total_usd=11_250.0,
        justification="Synthetic Stage 2 equity-priority planting in Suncrest.",
        tool_context=ctx_ok,
    )
    assert executed["status"] == "executed"
    assert ctx_ok.state["_hitl_executed_in_turn"] is True
