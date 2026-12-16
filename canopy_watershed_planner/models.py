"""Strict Pydantic v2 JSON schemas for tool inputs, outputs, and agent responses.

Every tool validates its arguments with ``extra="forbid"`` models and returns a
validated JSON-serializable payload (or a ``ToolErrorResponse`` containing
explicit recovery instructions for the LLM).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictInput(BaseModel):
    """Base model rejecting unknown fields and stripping surrounding whitespace."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ToolErrorResponse(BaseModel):
    """Structured error envelope with guided recovery instructions for the LLM."""

    status: Literal["error"] = "error"
    error_code: str = Field(description="Machine-readable error identifier.")
    message: str = Field(description="Human-readable explanation of what failed.")
    recovery_instructions: str = Field(
        description="Concrete next steps the agent should take to recover without crashing."
    )
    valid_options: list[str] = Field(
        default_factory=list,
        description="Optional list of valid identifiers/values the agent can choose from.",
    )
    retryable: bool = Field(
        default=True,
        description="Whether retrying with corrected arguments is expected to succeed.",
    )


# ---------------------------------------------------------------------------
# Parcel & Equity Schemas
# ---------------------------------------------------------------------------


class LookupParcelsInput(StrictInput):
    district: str | None = Field(
        default=None,
        description="Optional fictional district filter (e.g., 'Suncrest', 'Mesa Flats').",
    )
    min_heat_anomaly_c: float | None = Field(
        default=None,
        ge=0.0,
        le=15.0,
        description="Optional minimum urban heat-island anomaly in degrees Celsius.",
    )
    min_equity_index: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Optional minimum equity vulnerability index (0.0 to 1.0).",
    )
    max_current_canopy_pct: float | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Optional upper bound on existing canopy coverage percentage.",
    )
    require_reclaimed_water: bool = Field(
        default=False,
        description="If True, only return parcels with reclaimed drip irrigation access.",
    )
    limit: int = Field(default=6, ge=1, le=20, description="Maximum number of parcels to return.")


class ParcelRecord(BaseModel):
    parcel_id: str
    district: str
    site_name: str
    land_use: str
    area_hectares: float
    plantable_spots: int
    current_canopy_pct: float
    target_canopy_pct: float
    heat_island_anomaly_c: float
    equity_vulnerability_index: float
    soil_type: str
    soil_ph: float
    irrigation_access: str
    overhead_power_lines: bool
    stormwater_runoff_risk: str
    prep_cost_per_tree_usd: float


class LookupParcelsOutput(BaseModel):
    status: Literal["ok"] = "ok"
    data_disclaimer: str = "Synthetic demo data (Veridian Valley)."
    total_matches: int
    parcels: list[ParcelRecord]


class EvaluateParcelPriorityInput(StrictInput):
    parcel_ids: list[str] = Field(
        min_length=1,
        max_length=10,
        description="List of Veridian Valley parcel IDs (e.g., ['VV-SC-101', 'VV-MF-202']).",
    )
    heat_weight: float = Field(default=0.35, ge=0.0, le=1.0)
    equity_weight: float = Field(default=0.35, ge=0.0, le=1.0)
    canopy_gap_weight: float = Field(default=0.20, ge=0.0, le=1.0)
    stormwater_weight: float = Field(default=0.10, ge=0.0, le=1.0)


class RankedParcel(BaseModel):
    rank: int
    parcel_id: str
    site_name: str
    district: str
    composite_priority_score: float = Field(ge=0.0, le=100.0)
    canopy_gap_pct: float
    rationale: str


class EvaluateParcelPriorityOutput(BaseModel):
    status: Literal["ok"] = "ok"
    normalized_weights: dict[str, float]
    ranked_parcels: list[RankedParcel]


# ---------------------------------------------------------------------------
# Ecology & Budget Schemas
# ---------------------------------------------------------------------------

SoilType = Literal["compacted_clay", "sandy_loam", "alkaline_sandy", "alluvial_loam"]
DroughtTolerance = Literal["moderate", "high", "very_high"]


class RecommendSpeciesInput(StrictInput):
    soil_type: SoilType = Field(description="Soil classification of the target parcel.")
    overhead_power_lines: bool = Field(
        default=False,
        description="If True, restrict results to compact utility-line-safe species.",
    )
    min_drought_tolerance: DroughtTolerance = Field(
        default="high",
        description="Minimum drought tolerance required by site conditions or drought ordinance.",
    )
    max_results: int = Field(default=4, ge=1, le=10)


class SpeciesRecommendation(BaseModel):
    species_id: str
    common_name: str
    scientific_name: str
    drought_tolerance: DroughtTolerance
    utility_line_safe: bool
    establishment_water_liters_per_week: int
    sapling_unit_cost_usd: float
    annual_co2_sequestration_kg: float
    annual_stormwater_interception_liters: int
    pollinator_value: str


class RecommendSpeciesOutput(BaseModel):
    status: Literal["ok"] = "ok"
    filters_applied: dict[str, Any]
    recommendations: list[SpeciesRecommendation]


class EstimateBudgetInput(StrictInput):
    parcel_id: str = Field(description="Target parcel ID (e.g., 'VV-SC-101').")
    species_id: str = Field(description="Native species ID (e.g., 'SP-DESERT-WILLOW').")
    quantity: int = Field(ge=1, le=1000, description="Number of saplings to plant.")
    include_two_year_maintenance: bool = Field(
        default=True,
        description="Include synthetic 2-year mulching/watering establishment reserve ($45/tree).",
    )
    available_budget_usd: float | None = Field(
        default=None,
        gt=0,
        description="Optional budget ceiling to verify affordability.",
    )


class EstimateBudgetOutput(BaseModel):
    status: Literal["ok"] = "ok"
    parcel_id: str
    species_id: str
    species_name: str
    quantity: int
    sapling_cost_usd: float
    site_prep_cost_usd: float
    maintenance_reserve_usd: float
    total_cost_usd: float
    within_budget: bool | None = None
    remaining_budget_usd: float | None = None
    weekly_establishment_water_liters: int
    estimated_annual_co2_kg_at_maturity: float
    estimated_annual_stormwater_liters_at_maturity: int
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Watershed & Drought Ordinance Schemas
# ---------------------------------------------------------------------------


class DroughtStageInput(StrictInput):
    stage: int = Field(ge=1, le=4, description="Drought stage number between 1 and 4.")


class ReservoirStatus(BaseModel):
    reservoir_id: str
    name: str
    storage_pct: float
    historical_avg_pct: float
    capacity_million_m3: float


class WatershedStatusOutput(BaseModel):
    status: Literal["ok"] = "ok"
    basin_name: str
    as_of_date: str
    current_drought_stage: int
    combined_storage_pct: float
    groundwater_index: float
    seasonal_rainfall_pct_of_normal: float
    reclaimed_water_available: bool
    reservoirs: list[ReservoirStatus]
    recommended_stage_by_storage: int


class DroughtOrdinanceOutput(BaseModel):
    status: Literal["ok"] = "ok"
    stage: int
    stage_name: str
    trigger_storage_pct: float
    target_reduction_pct: int
    allowed_watering_days_per_week: int
    new_tree_planting_rule: str
    minimum_species_drought_tolerance: DroughtTolerance
    requires_human_approval: bool


# ---------------------------------------------------------------------------
# Resident Rebate (PII-Redacted) Schemas
# ---------------------------------------------------------------------------


class LookupRebateInput(StrictInput):
    application_id: str = Field(
        description="Synthetic rebate application ID (e.g., 'REB-2026-0001')."
    )


class RedactedRebateOutput(BaseModel):
    status: Literal["ok"] = "ok"
    application_id: str
    district: str
    requested_species_id: str
    quantity: int
    requested_rebate_usd: float
    application_status: str
    submitted_date: str
    applicant_contact_redacted: dict[str, str] = Field(
        description="Redacted contact fields — raw PII is never returned or logged."
    )
    pii_fields_redacted_count: int


# ---------------------------------------------------------------------------
# Memory Schemas
# ---------------------------------------------------------------------------


class SearchMemoryInput(StrictInput):
    query: str = Field(min_length=2, max_length=300, description="Search query for prior decisions.")
    top_k: int = Field(default=3, ge=1, le=10)


class RecordDecisionInput(StrictInput):
    topic: str = Field(min_length=3, max_length=120, description="Short topic label.")
    summary: str = Field(min_length=10, max_length=1500, description="Decision or rationale note.")
    tags: list[str] = Field(default_factory=list, max_length=8)


# ---------------------------------------------------------------------------
# High-Stakes Human-in-the-Loop (HITL) Action Schemas
# ---------------------------------------------------------------------------


class EnactIrrigationRestrictionInput(StrictInput):
    target_stage: int = Field(ge=1, le=4, description="Drought stage to enact (1 to 4).")
    districts: list[str] = Field(
        min_length=1,
        max_length=10,
        description="Target Veridian Valley districts (or ['ALL']).",
    )
    effective_date: str = Field(
        description="ISO-8601 date (YYYY-MM-DD) when the restriction takes effect.",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    justification: str = Field(min_length=10, max_length=800)


class SubmitPurchaseOrderInput(StrictInput):
    parcel_id: str = Field(description="Target parcel ID.")
    species_id: str = Field(description="Approved native species ID.")
    quantity: int = Field(ge=1, le=1000)
    vendor_name: str = Field(
        default="Veridian Native Nursery (Synthetic)",
        min_length=3,
        max_length=120,
    )
    estimated_total_usd: float = Field(gt=0, description="Total purchase order amount in USD.")
    justification: str = Field(min_length=10, max_length=800)

    @field_validator("species_id")
    @classmethod
    def uppercase_species_id(cls, value: str) -> str:
        return value.upper()


class ActionExecutionOutput(BaseModel):
    status: Literal["awaiting_human_confirmation", "executed", "rejected"]
    action_type: str
    reference_id: str
    message: str
    summary: dict[str, Any]
    approver_note: str | None = None


# ---------------------------------------------------------------------------
# Structured Reviewer Output Schema (for ADK `output_schema`)
# ---------------------------------------------------------------------------


class PlanReviewResult(BaseModel):
    """Structured self-evaluation and equity review produced by the reviewer agent."""

    approved: bool = Field(description="True only if all ecological, equity, and budget checks pass.")
    overall_score: int = Field(ge=0, le=100, description="Overall plan quality score (0-100).")
    drought_compliant: bool
    equity_prioritized: bool
    within_budget: bool
    native_and_utility_safe: bool
    requires_human_confirmation_before_execution: bool = True
    findings: list[str] = Field(default_factory=list)
    recommended_revisions: list[str] = Field(default_factory=list)
    executive_summary: str


def export_tool_json_schemas() -> dict[str, dict[str, Any]]:
    """Return JSON Schema definitions for all strict tool input models."""
    models: list[type[BaseModel]] = [
        LookupParcelsInput,
        EvaluateParcelPriorityInput,
        RecommendSpeciesInput,
        EstimateBudgetInput,
        DroughtStageInput,
        LookupRebateInput,
        SearchMemoryInput,
        RecordDecisionInput,
        EnactIrrigationRestrictionInput,
        SubmitPurchaseOrderInput,
        PlanReviewResult,
    ]
    return {model.__name__: model.model_json_schema() for model in models}
