"""Tests verifying tool docstrings, strict JSON schemas, outputs, and guided errors."""

from __future__ import annotations

import inspect

from canopy_watershed_planner.models import export_tool_json_schemas
from canopy_watershed_planner.tools.ecology import (
    estimate_reforestation_budget_and_impact,
    recommend_native_tree_species,
)
from canopy_watershed_planner.tools.memory_tools import (
    record_planning_decision_note,
    search_planning_memory_store,
)
from canopy_watershed_planner.tools.parcels import (
    evaluate_parcel_equity_priority,
    lookup_candidate_planting_parcels,
)
from canopy_watershed_planner.tools.rebates import lookup_resident_rebate_application
from canopy_watershed_planner.tools.watershed import (
    get_watershed_drought_status,
    retrieve_drought_ordinance_rules,
)
from evals.run_eval import TOOL_REGISTRY


def test_all_tools_have_comprehensive_docstrings() -> None:
    for name, fn in TOOL_REGISTRY.items():
        doc = inspect.getdoc(fn)
        assert doc and len(doc) >= 100, f"Tool '{name}' docstring is missing or too short."
        assert "Returns:" in doc, f"Tool '{name}' docstring must document Returns."


def test_json_schemas_exported_with_strict_additional_properties() -> None:
    schemas = export_tool_json_schemas()
    assert len(schemas) >= 10
    for schema_name, schema in schemas.items():
        if schema_name.endswith("Input"):
            assert schema.get("additionalProperties") is False, schema_name


def test_lookup_parcels_filters_and_guided_error() -> None:
    res = lookup_candidate_planting_parcels(district="suncrest", require_reclaimed_water=True)
    assert res["status"] == "ok"
    assert res["total_matches"] == 1
    assert res["parcels"][0]["parcel_id"] == "VV-SC-101"

    err = lookup_candidate_planting_parcels(district="Nonexistent")
    assert err["status"] == "error"
    assert err["error_code"] == "UNKNOWN_DISTRICT"
    assert err["recovery_instructions"]
    assert "Suncrest" in err["valid_options"]


def test_evaluate_parcel_priority_ranking_and_zero_weights() -> None:
    res = evaluate_parcel_equity_priority(["VV-CG-509", "VV-SC-101", "VV-MF-202"])
    assert res["status"] == "ok"
    assert res["ranked_parcels"][0]["parcel_id"] == "VV-SC-101"
    assert res["ranked_parcels"][-1]["parcel_id"] == "VV-CG-509"

    zero = evaluate_parcel_equity_priority(["VV-SC-101"], 0.0, 0.0, 0.0, 0.0)
    assert zero["status"] == "error"
    assert zero["error_code"] == "ZERO_WEIGHT_SUM"


def test_recommend_species_respects_power_lines_and_drought() -> None:
    res = recommend_native_tree_species(
        soil_type="compacted_clay",
        overhead_power_lines=True,
        min_drought_tolerance="high",
    )
    assert res["status"] == "ok"
    ids = {sp["species_id"] for sp in res["recommendations"]}
    assert "SP-DESERT-WILLOW" in ids
    assert "SP-VALLEY-OAK" not in ids
    assert all(sp["utility_line_safe"] for sp in res["recommendations"])

    bad = recommend_native_tree_species(soil_type="moon_dust")
    assert bad["status"] == "error"
    assert bad["error_code"] == "INVALID_SPECIES_FILTER"
    assert "compacted_clay" in bad["valid_options"]


def test_budget_estimation_math_and_warnings() -> None:
    res = estimate_reforestation_budget_and_impact(
        parcel_id="VV-SC-101",
        species_id="SP-DESERT-WILLOW",
        quantity=50,
        include_two_year_maintenance=True,
        available_budget_usd=20_000.0,
    )
    assert res["status"] == "ok"
    # (95 sapling + 85 prep + 45 maint) * 50 = 11,250
    assert res["total_cost_usd"] == 11_250.0
    assert res["within_budget"] is True
    assert res["remaining_budget_usd"] == 8_750.0
    assert res["warnings"] == []

    over_cap = estimate_reforestation_budget_and_impact(
        parcel_id="VV-SC-101",
        species_id="SP-DESERT-WILLOW",
        quantity=999,
    )
    assert over_cap["status"] == "error"
    assert over_cap["error_code"] == "EXCEEDS_PARCEL_CAPACITY"


def test_watershed_status_and_ordinances() -> None:
    status = get_watershed_drought_status()
    assert status["status"] == "ok"
    assert status["current_drought_stage"] == 2
    assert status["recommended_stage_by_storage"] == 2

    rule = retrieve_drought_ordinance_rules(2)
    assert rule["status"] == "ok"
    assert rule["minimum_species_drought_tolerance"] == "high"
    assert rule["requires_human_approval"] is True

    invalid = retrieve_drought_ordinance_rules(0)
    assert invalid["status"] == "error"
    assert invalid["error_code"] == "INVALID_DROUGHT_STAGE"


def test_rebate_lookup_redacts_all_pii() -> None:
    res = lookup_resident_rebate_application("REB-2026-0001")
    assert res["status"] == "ok"
    assert res["pii_fields_redacted_count"] >= 5
    contact = res["applicant_contact_redacted"]
    assert contact["applicant_name"] == "[REDACTED_PERSON]"
    assert contact["applicant_email"] == "[REDACTED_EMAIL]"
    assert contact["applicant_phone"] == "[REDACTED_PHONE]"
    assert contact["street_address"] == "[REDACTED_ADDRESS]"
    assert contact["tax_id_last4"] == "[REDACTED_TAX_ID]"


def test_memory_tools_roundtrip_with_pii_redaction() -> None:
    saved = record_planning_decision_note(
        topic="Alder Creek native buffer note",
        summary="Coordinate with alex.test@example.com for riparian mulching on VV-AC-301.",
        tags=["alder-creek", "riparian"],
    )
    assert saved["status"] == "ok"
    assert "alex.test@example.com" not in saved["memory"]["summary"]
    assert "[REDACTED_EMAIL]" in saved["memory"]["summary"]

    found = search_planning_memory_store("Alder Creek riparian mulching", top_k=3)
    assert found["status"] == "ok"
    assert any("Alder Creek" in m["topic"] for m in found["memories"])
