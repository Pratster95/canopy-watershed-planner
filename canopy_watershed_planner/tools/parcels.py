"""Tools for discovering and ranking synthetic Veridian Valley planting parcels."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from canopy_watershed_planner.data.loader import load_parcels
from canopy_watershed_planner.models import (
    EvaluateParcelPriorityInput,
    EvaluateParcelPriorityOutput,
    LookupParcelsInput,
    LookupParcelsOutput,
    ParcelRecord,
    RankedParcel,
    ToolErrorResponse,
)

_RUNOFF_SCORE = {"low": 0.25, "medium": 0.50, "high": 0.80, "very_high": 1.00}


def lookup_candidate_planting_parcels(
    district: str | None = None,
    min_heat_anomaly_c: float | None = None,
    min_equity_index: float | None = None,
    max_current_canopy_pct: float | None = None,
    require_reclaimed_water: bool = False,
    limit: int = 6,
) -> dict[str, Any]:
    """Search synthetic Veridian Valley municipal parcels eligible for tree planting.

    Use this tool first when a planner asks where to plant trees, reduce urban heat
    islands, or improve canopy equity. Results include soil type, plantable spots,
    irrigation access, and whether overhead power lines restrict mature tree height.

    Args:
        district: Optional fictional neighborhood filter (case-insensitive), such as
            ``"Suncrest"``, ``"Mesa Flats"``, ``"Alder Creek"``, ``"Oakridge Basin"``,
            or ``"Cedar Grove"``.
        min_heat_anomaly_c: Optional minimum heat-island anomaly in degrees Celsius
            (0.0 to 15.0).
        min_equity_index: Optional minimum equity vulnerability index (0.0 to 1.0;
            higher means higher priority).
        max_current_canopy_pct: Optional maximum existing tree canopy percentage
            (0.0 to 100.0).
        require_reclaimed_water: If True, return only parcels with reclaimed drip
            irrigation ready (recommended during Drought Stage 2+).
        limit: Maximum number of matching parcels to return (1 to 20).

    Returns:
        A JSON-serializable dict matching ``LookupParcelsOutput`` on success, or
        ``ToolErrorResponse`` with ``recovery_instructions`` and valid district names
        if validation fails or a district is unknown.
    """
    try:
        params = LookupParcelsInput(
            district=district,
            min_heat_anomaly_c=min_heat_anomaly_c,
            min_equity_index=min_equity_index,
            max_current_canopy_pct=max_current_canopy_pct,
            require_reclaimed_water=require_reclaimed_water,
            limit=limit,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_PARCEL_FILTER",
            message=f"One or more parcel filter arguments are invalid: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Ensure min_heat_anomaly_c is 0-15, min_equity_index is 0-1, "
                "max_current_canopy_pct is 0-100, and limit is 1-20."
            ),
        ).model_dump()

    all_parcels = load_parcels()
    valid_districts = sorted({p["district"] for p in all_parcels})

    if params.district is not None and params.district.lower() not in {
        d.lower() for d in valid_districts
    }:
        return ToolErrorResponse(
            error_code="UNKNOWN_DISTRICT",
            message=f"District '{params.district}' does not exist in Veridian Valley.",
            recovery_instructions=(
                "Retry with one of the valid_options districts, or omit `district` "
                "to search across the entire synthetic city."
            ),
            valid_options=valid_districts,
        ).model_dump()

    matches: list[dict[str, Any]] = []
    for parcel in all_parcels:
        if params.district and parcel["district"].lower() != params.district.lower():
            continue
        if (
            params.min_heat_anomaly_c is not None
            and parcel["heat_island_anomaly_c"] < params.min_heat_anomaly_c
        ):
            continue
        if (
            params.min_equity_index is not None
            and parcel["equity_vulnerability_index"] < params.min_equity_index
        ):
            continue
        if (
            params.max_current_canopy_pct is not None
            and parcel["current_canopy_pct"] > params.max_current_canopy_pct
        ):
            continue
        if params.require_reclaimed_water and parcel["irrigation_access"] != "reclaimed_drip_ready":
            continue
        matches.append(parcel)

    matches.sort(
        key=lambda p: (p["equity_vulnerability_index"], p["heat_island_anomaly_c"]),
        reverse=True,
    )
    selected = [ParcelRecord(**p) for p in matches[: params.limit]]
    return LookupParcelsOutput(total_matches=len(matches), parcels=selected).model_dump()


def evaluate_parcel_equity_priority(
    parcel_ids: list[str],
    heat_weight: float = 0.35,
    equity_weight: float = 0.35,
    canopy_gap_weight: float = 0.20,
    stormwater_weight: float = 0.10,
) -> dict[str, Any]:
    """Compute a normalized multi-criteria priority score (0-100) for candidate parcels.

    Weights are automatically normalized to sum to 1.0 unless all four weights are 0.

    Args:
        parcel_ids: Non-empty list of synthetic Veridian Valley parcel IDs (e.g.,
            ``["VV-SC-101", "VV-MF-202"]``).
        heat_weight: Relative weight for urban heat-island anomaly (0.0 to 1.0).
        equity_weight: Relative weight for equity vulnerability index (0.0 to 1.0).
        canopy_gap_weight: Relative weight for gap between target and current canopy
            percentage (0.0 to 1.0).
        stormwater_weight: Relative weight for stormwater runoff risk (0.0 to 1.0).

    Returns:
        A dict matching ``EvaluateParcelPriorityOutput`` listing ranked parcels, or
        ``ToolErrorResponse`` when any parcel ID is unknown or weights are invalid.
    """
    try:
        params = EvaluateParcelPriorityInput(
            parcel_ids=parcel_ids,
            heat_weight=heat_weight,
            equity_weight=equity_weight,
            canopy_gap_weight=canopy_gap_weight,
            stormwater_weight=stormwater_weight,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_PRIORITY_INPUT",
            message=f"Invalid parcel ranking arguments: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Provide 1-10 parcel IDs and numeric weights between 0.0 and 1.0."
            ),
        ).model_dump()

    total_weight = (
        params.heat_weight
        + params.equity_weight
        + params.canopy_gap_weight
        + params.stormwater_weight
    )
    if total_weight <= 0:
        return ToolErrorResponse(
            error_code="ZERO_WEIGHT_SUM",
            message="All scoring weights cannot be zero.",
            recovery_instructions="Set at least one weight > 0 (defaults: 0.35, 0.35, 0.20, 0.10).",
        ).model_dump()

    weights = {
        "heat": round(params.heat_weight / total_weight, 4),
        "equity": round(params.equity_weight / total_weight, 4),
        "canopy_gap": round(params.canopy_gap_weight / total_weight, 4),
        "stormwater": round(params.stormwater_weight / total_weight, 4),
    }

    by_id = {p["parcel_id"].upper(): p for p in load_parcels()}
    missing = [pid for pid in params.parcel_ids if pid.upper() not in by_id]
    if missing:
        return ToolErrorResponse(
            error_code="UNKNOWN_PARCEL_ID",
            message=f"Unknown parcel ID(s): {', '.join(missing)}.",
            recovery_instructions=(
                "Call `lookup_candidate_planting_parcels` or choose from valid_options."
            ),
            valid_options=sorted(by_id.keys()),
        ).model_dump()

    scored: list[tuple[float, dict[str, Any], float]] = []
    seen: set[str] = set()
    for raw_pid in params.parcel_ids:
        pid = raw_pid.upper()
        if pid in seen:
            continue
        seen.add(pid)
        parcel = by_id[pid]
        heat_norm = min(parcel["heat_island_anomaly_c"] / 6.0, 1.0)
        equity_norm = float(parcel["equity_vulnerability_index"])
        canopy_gap = max(0.0, parcel["target_canopy_pct"] - parcel["current_canopy_pct"])
        canopy_norm = min(canopy_gap / 30.0, 1.0)
        storm_norm = _RUNOFF_SCORE.get(parcel["stormwater_runoff_risk"], 0.5)

        composite = 100.0 * (
            weights["heat"] * heat_norm
            + weights["equity"] * equity_norm
            + weights["canopy_gap"] * canopy_norm
            + weights["stormwater"] * storm_norm
        )
        scored.append((round(composite, 2), parcel, round(canopy_gap, 1)))

    scored.sort(key=lambda item: item[0], reverse=True)
    ranked = [
        RankedParcel(
            rank=idx + 1,
            parcel_id=parcel["parcel_id"],
            site_name=parcel["site_name"],
            district=parcel["district"],
            composite_priority_score=score,
            canopy_gap_pct=gap,
            rationale=(
                f"Heat +{parcel['heat_island_anomaly_c']}°C, equity "
                f"{parcel['equity_vulnerability_index']:.2f}, canopy gap {gap}%, "
                f"runoff risk {parcel['stormwater_runoff_risk']}."
            ),
        )
        for idx, (score, parcel, gap) in enumerate(scored)
    ]
    return EvaluateParcelPriorityOutput(
        normalized_weights=weights, ranked_parcels=ranked
    ).model_dump()
