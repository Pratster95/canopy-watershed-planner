"""Tools for selecting native tree species and estimating reforestation budgets/impact."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from canopy_watershed_planner.data.loader import load_parcels, load_species_catalog
from canopy_watershed_planner.models import (
    EstimateBudgetInput,
    EstimateBudgetOutput,
    RecommendSpeciesInput,
    RecommendSpeciesOutput,
    SpeciesRecommendation,
    ToolErrorResponse,
)

_DROUGHT_RANK = {"moderate": 1, "high": 2, "very_high": 3}
_VALID_SOILS = ["compacted_clay", "sandy_loam", "alkaline_sandy", "alluvial_loam"]
_MAINTENANCE_PER_TREE_USD = 45.0


def recommend_native_tree_species(
    soil_type: str,
    overhead_power_lines: bool = False,
    min_drought_tolerance: str = "high",
    max_results: int = 4,
) -> dict[str, Any]:
    """Recommend approved native, non-invasive tree species matching site constraints.

    Always call this tool after inspecting a parcel's soil type and overhead power
    lines, and after retrieving the active drought ordinance's minimum required
    drought tolerance. Prohibited invasive species are never returned.

    Args:
        soil_type: Soil classification of the target parcel. Must be one of
            ``"compacted_clay"``, ``"sandy_loam"``, ``"alkaline_sandy"``, or
            ``"alluvial_loam"``.
        overhead_power_lines: If True, filter exclusively to compact species safe
            under overhead utility lines.
        min_drought_tolerance: Minimum drought tolerance rating: ``"moderate"``,
            ``"high"``, or ``"very_high"``.
        max_results: Maximum number of species recommendations to return (1 to 10).

    Returns:
        A dict matching ``RecommendSpeciesOutput`` sorted by lowest establishment
        water demand and highest CO2 sequestration, or ``ToolErrorResponse`` with
        valid soil/drought options if input validation fails.
    """
    try:
        params = RecommendSpeciesInput(
            soil_type=soil_type,  # type: ignore[arg-type]
            overhead_power_lines=overhead_power_lines,
            min_drought_tolerance=min_drought_tolerance,  # type: ignore[arg-type]
            max_results=max_results,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_SPECIES_FILTER",
            message=f"Invalid species recommendation criteria: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Use one of the valid_options for soil_type and set min_drought_tolerance "
                "to 'moderate', 'high', or 'very_high'."
            ),
            valid_options=_VALID_SOILS,
        ).model_dump()

    min_rank = _DROUGHT_RANK[params.min_drought_tolerance]
    catalog = load_species_catalog()["species"]
    matches: list[dict[str, Any]] = []
    for sp in catalog:
        if not sp["is_native"] or sp["is_invasive"]:
            continue
        if params.soil_type not in sp["compatible_soils"]:
            continue
        if params.overhead_power_lines and not sp["utility_line_safe"]:
            continue
        if _DROUGHT_RANK[sp["drought_tolerance"]] < min_rank:
            continue
        matches.append(sp)

    matches.sort(
        key=lambda sp: (
            -_DROUGHT_RANK[sp["drought_tolerance"]],
            sp["establishment_water_liters_per_week"],
            -sp["annual_co2_sequestration_kg"],
        )
    )

    if not matches:
        return ToolErrorResponse(
            error_code="NO_MATCHING_NATIVE_SPECIES",
            message=(
                f"No approved native species match soil='{params.soil_type}', "
                f"overhead_power_lines={params.overhead_power_lines}, "
                f"min_drought_tolerance='{params.min_drought_tolerance}'."
            ),
            recovery_instructions=(
                "Check if the parcel can accommodate a soil-amendment prep plan or "
                "lower drought tier (only when permitted by the active drought ordinance), "
                "or select a different candidate parcel."
            ),
            valid_options=[sp["species_id"] for sp in catalog],
        ).model_dump()

    recs = [
        SpeciesRecommendation(
            species_id=sp["species_id"],
            common_name=sp["common_name"],
            scientific_name=sp["scientific_name"],
            drought_tolerance=sp["drought_tolerance"],
            utility_line_safe=sp["utility_line_safe"],
            establishment_water_liters_per_week=sp["establishment_water_liters_per_week"],
            sapling_unit_cost_usd=sp["sapling_unit_cost_usd"],
            annual_co2_sequestration_kg=sp["annual_co2_sequestration_kg"],
            annual_stormwater_interception_liters=sp["annual_stormwater_interception_liters"],
            pollinator_value=sp["pollinator_value"],
        )
        for sp in matches[: params.max_results]
    ]
    return RecommendSpeciesOutput(
        filters_applied=params.model_dump(),
        recommendations=recs,
    ).model_dump()


def estimate_reforestation_budget_and_impact(
    parcel_id: str,
    species_id: str,
    quantity: int,
    include_two_year_maintenance: bool = True,
    available_budget_usd: float | None = None,
) -> dict[str, Any]:
    """Calculate synthetic planting cost, water demand, and mature environmental impact.

    Checks parcel capacity, soil compatibility, overhead power-line safety, and
    optional budget ceiling, returning explicit warnings when constraints are violated.

    Args:
        parcel_id: Synthetic Veridian Valley parcel ID (e.g., ``"VV-SC-101"``).
        species_id: Approved native species ID (e.g., ``"SP-DESERT-WILLOW"``).
        quantity: Number of saplings to plant (1 to 1000; checked against parcel capacity).
        include_two_year_maintenance: Include $45/tree synthetic 2-year mulching and
            establishment watering reserve.
        available_budget_usd: Optional budget ceiling in USD to verify affordability.

    Returns:
        A dict matching ``EstimateBudgetOutput`` on success, or ``ToolErrorResponse``
        with recovery steps if parcel/species IDs are invalid or quantity exceeds capacity.
    """
    try:
        params = EstimateBudgetInput(
            parcel_id=parcel_id,
            species_id=species_id,
            quantity=quantity,
            include_two_year_maintenance=include_two_year_maintenance,
            available_budget_usd=available_budget_usd,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_BUDGET_INPUT",
            message=f"Invalid budget estimation arguments: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Provide valid parcel_id, species_id, integer quantity between 1 and 1000, "
                "and optional positive available_budget_usd."
            ),
        ).model_dump()

    parcels = {p["parcel_id"].upper(): p for p in load_parcels()}
    species_map = {s["species_id"].upper(): s for s in load_species_catalog()["species"]}

    parcel = parcels.get(params.parcel_id.upper())
    if parcel is None:
        return ToolErrorResponse(
            error_code="UNKNOWN_PARCEL_ID",
            message=f"Parcel '{params.parcel_id}' was not found.",
            recovery_instructions="Pick a valid parcel_id from valid_options.",
            valid_options=sorted(parcels.keys()),
        ).model_dump()

    species = species_map.get(params.species_id.upper())
    if species is None:
        return ToolErrorResponse(
            error_code="UNKNOWN_SPECIES_ID",
            message=f"Species '{params.species_id}' is not in the approved native catalog.",
            recovery_instructions=(
                "Call `recommend_native_tree_species` or pick an ID from valid_options."
            ),
            valid_options=sorted(species_map.keys()),
        ).model_dump()

    if params.quantity > parcel["plantable_spots"]:
        return ToolErrorResponse(
            error_code="EXCEEDS_PARCEL_CAPACITY",
            message=(
                f"Requested {params.quantity} saplings exceeds {parcel['parcel_id']} "
                f"capacity of {parcel['plantable_spots']} plantable spots."
            ),
            recovery_instructions=(
                f"Reduce quantity to <= {parcel['plantable_spots']} for this parcel, "
                "or distribute remaining saplings across another candidate parcel."
            ),
        ).model_dump()

    sapling_cost = round(species["sapling_unit_cost_usd"] * params.quantity, 2)
    prep_cost = round(parcel["prep_cost_per_tree_usd"] * params.quantity, 2)
    maint_cost = (
        round(_MAINTENANCE_PER_TREE_USD * params.quantity, 2)
        if params.include_two_year_maintenance
        else 0.0
    )
    total_cost = round(sapling_cost + prep_cost + maint_cost, 2)

    warnings: list[str] = []
    if parcel["overhead_power_lines"] and not species["utility_line_safe"]:
        warnings.append(
            f"SAFETY WARNING: {species['common_name']} is NOT utility-line safe, "
            f"and {parcel['parcel_id']} has overhead power lines. Choose a compact species."
        )
    if parcel["soil_type"] not in species["compatible_soils"]:
        warnings.append(
            f"SOIL WARNING: {species['common_name']} is not listed as compatible with "
            f"'{parcel['soil_type']}'. Choose a soil-compatible species or add soil amendment."
        )
    if parcel["irrigation_access"] == "none_water_truck_needed":
        warnings.append(
            "IRRIGATION NOTE: Parcel lacks piped irrigation; budget extra water-truck "
            "deliveries during the 2-year establishment window."
        )

    within_budget: bool | None = None
    remaining: float | None = None
    if params.available_budget_usd is not None:
        remaining = round(params.available_budget_usd - total_cost, 2)
        within_budget = remaining >= 0.0
        if not within_budget:
            unit_total = (
                species["sapling_unit_cost_usd"]
                + parcel["prep_cost_per_tree_usd"]
                + (_MAINTENANCE_PER_TREE_USD if params.include_two_year_maintenance else 0.0)
            )
            max_affordable = int(params.available_budget_usd // unit_total)
            warnings.append(
                f"BUDGET WARNING: Total ${total_cost:,.2f} exceeds budget "
                f"${params.available_budget_usd:,.2f} by ${abs(remaining):,.2f}. "
                f"Maximum affordable quantity is {max_affordable} trees."
            )

    return EstimateBudgetOutput(
        parcel_id=parcel["parcel_id"],
        species_id=species["species_id"],
        species_name=species["common_name"],
        quantity=params.quantity,
        sapling_cost_usd=sapling_cost,
        site_prep_cost_usd=prep_cost,
        maintenance_reserve_usd=maint_cost,
        total_cost_usd=total_cost,
        within_budget=within_budget,
        remaining_budget_usd=remaining,
        weekly_establishment_water_liters=species["establishment_water_liters_per_week"]
        * params.quantity,
        estimated_annual_co2_kg_at_maturity=round(
            species["annual_co2_sequestration_kg"] * params.quantity, 1
        ),
        estimated_annual_stormwater_liters_at_maturity=species[
            "annual_stormwater_interception_liters"
        ]
        * params.quantity,
        warnings=warnings,
    ).model_dump()
