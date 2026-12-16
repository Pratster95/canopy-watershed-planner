"""Tools for querying synthetic watershed reservoir status and drought ordinances."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from canopy_watershed_planner.data.loader import load_watershed_data
from canopy_watershed_planner.models import (
    DroughtOrdinanceOutput,
    DroughtStageInput,
    ReservoirStatus,
    ToolErrorResponse,
    WatershedStatusOutput,
)


def _recommended_stage(combined_storage_pct: float) -> int:
    if combined_storage_pct <= 20.0:
        return 4
    if combined_storage_pct <= 35.0:
        return 3
    if combined_storage_pct <= 50.0:
        return 2
    return 1


def get_watershed_drought_status() -> dict[str, Any]:
    """Retrieve current synthetic reservoir storage, groundwater index, and drought stage.

    Call this tool before recommending tree species or irrigation restrictions so
    that planning aligns with Veridian Valley's current water supply conditions.

    Returns:
        A dict matching ``WatershedStatusOutput`` including capacity-weighted combined
        reservoir storage percentage and the recommended drought stage.
    """
    data = load_watershed_data()
    reservoirs = [ReservoirStatus(**r) for r in data["reservoirs"]]
    total_cap = sum(r.capacity_million_m3 for r in reservoirs)
    weighted_storage = sum(r.storage_pct * r.capacity_million_m3 for r in reservoirs) / total_cap
    combined_pct = round(weighted_storage, 2)

    return WatershedStatusOutput(
        basin_name=data["basin_name"],
        as_of_date=data["_metadata"]["as_of_date"],
        current_drought_stage=int(data["current_drought_stage"]),
        combined_storage_pct=combined_pct,
        groundwater_index=float(data["groundwater_index"]),
        seasonal_rainfall_pct_of_normal=float(data["seasonal_rainfall_pct_of_normal"]),
        reclaimed_water_available=bool(data["reclaimed_water_available"]),
        reservoirs=reservoirs,
        recommended_stage_by_storage=_recommended_stage(combined_pct),
    ).model_dump()


def retrieve_drought_ordinance_rules(stage: int) -> dict[str, Any]:
    """Retrieve synthetic municipal watering and tree-planting rules for a drought stage.

    Args:
        stage: Integer drought stage between 1 (Watch) and 4 (Critical Shortage).

    Returns:
        A dict matching ``DroughtOrdinanceOutput`` detailing allowed watering days,
        minimum required species drought tolerance, and whether human approval is
        required to enact the stage; or ``ToolErrorResponse`` if stage is out of range.
    """
    try:
        params = DroughtStageInput(stage=stage)
    except ValidationError:
        return ToolErrorResponse(
            error_code="INVALID_DROUGHT_STAGE",
            message=f"Drought stage '{stage}' is out of range.",
            recovery_instructions="Retry with an integer stage from valid_options (1, 2, 3, or 4).",
            valid_options=["1", "2", "3", "4"],
        ).model_dump()

    ordinances = load_watershed_data()["drought_ordinances"]
    rule = ordinances[str(params.stage)]
    return DroughtOrdinanceOutput(
        stage=params.stage,
        stage_name=rule["stage_name"],
        trigger_storage_pct=float(rule["trigger_storage_pct"]),
        target_reduction_pct=int(rule["target_reduction_pct"]),
        allowed_watering_days_per_week=int(rule["allowed_watering_days_per_week"]),
        new_tree_planting_rule=rule["new_tree_planting_rule"],
        minimum_species_drought_tolerance=rule["minimum_species_drought_tolerance"],
        requires_human_approval=bool(rule["requires_human_approval"]),
    ).model_dump()
