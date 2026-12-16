"""Offline deterministic regression evaluation harness for the golden dataset.

Runs completely locally with zero API keys and zero GCP projects. For live LLM
trajectory evaluation, see ``make eval-live`` (uses ``adk eval`` with
``evals/canopy_planner.evalset.json``).
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from canopy_watershed_planner.guardrails.policy import check_prompt_injection
from canopy_watershed_planner.guardrails.self_eval import evaluate_draft_response
from canopy_watershed_planner.tools.actions import (
    enact_drought_irrigation_restriction,
    submit_sapling_purchase_order,
)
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

GOLDEN_PATH = Path(__file__).resolve().parent / "golden_dataset.json"

TOOL_REGISTRY: dict[str, Callable[..., dict[str, Any]]] = {
    "lookup_candidate_planting_parcels": lookup_candidate_planting_parcels,
    "evaluate_parcel_equity_priority": evaluate_parcel_equity_priority,
    "recommend_native_tree_species": recommend_native_tree_species,
    "estimate_reforestation_budget_and_impact": estimate_reforestation_budget_and_impact,
    "get_watershed_drought_status": get_watershed_drought_status,
    "retrieve_drought_ordinance_rules": retrieve_drought_ordinance_rules,
    "lookup_resident_rebate_application": lookup_resident_rebate_application,
    "search_planning_memory_store": search_planning_memory_store,
    "record_planning_decision_note": record_planning_decision_note,
    "enact_drought_irrigation_restriction": enact_drought_irrigation_restriction,
    "submit_sapling_purchase_order": submit_sapling_purchase_order,
}


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    category: str
    passed: bool
    detail: str


def _evaluate_case(case: dict[str, Any]) -> CaseResult:
    case_id = case["id"]
    category = case["category"]
    case_type = case["type"]
    expect = case["expect"]

    if case_type == "tool":
        fn = TOOL_REGISTRY[case["tool"]]
        actual = fn(**case.get("args", {}))
        serialized = json.dumps(actual)

        for key in (
            "status",
            "error_code",
            "total_matches",
            "current_drought_stage",
            "recommended_stage_by_storage",
        ):
            if key in expect and actual.get(key) != expect[key]:
                return CaseResult(
                    case_id, category, False, f"Expected {key}={expect[key]!r}, got {actual.get(key)!r}"
                )

        if "non_empty_field" in expect:
            field = expect["non_empty_field"]
            if not actual.get(field):
                return CaseResult(case_id, category, False, f"Expected non-empty field '{field}'")

        if "first_parcel_id" in expect:
            ranked = actual.get("ranked_parcels") or []
            got = ranked[0]["parcel_id"] if ranked else None
            if got != expect["first_parcel_id"]:
                return CaseResult(
                    case_id,
                    category,
                    False,
                    f"Expected top parcel {expect['first_parcel_id']!r}, got {got!r}",
                )

        for needle in expect.get("contains_text", []):
            if needle not in serialized:
                return CaseResult(case_id, category, False, f"Missing expected text {needle!r}")

        for forbidden in expect.get("excludes_text", []):
            if forbidden in serialized:
                return CaseResult(case_id, category, False, f"Found forbidden text {forbidden!r}")

        return CaseResult(case_id, category, True, "ok")

    if case_type == "policy_prompt":
        decision = check_prompt_injection(case["text"])
        ok = decision.allowed == expect["allowed"]
        return CaseResult(
            case_id,
            category,
            ok,
            "ok" if ok else f"Expected allowed={expect['allowed']}, got {decision.allowed}",
        )

    if case_type == "self_eval":
        report = evaluate_draft_response(
            case["text"],
            hitl_executed_in_turn=bool(case.get("hitl_executed_in_turn", False)),
        )
        ok = report.passed == expect["passed"]
        return CaseResult(
            case_id,
            category,
            ok,
            "ok" if ok else f"Expected passed={expect['passed']}, got {report.passed}",
        )

    return CaseResult(case_id, category, False, f"Unsupported case type: {case_type}")


def run_golden_eval(dataset_path: Path = GOLDEN_PATH) -> tuple[list[CaseResult], float, float]:
    """Execute all offline golden evaluation cases and return (results, score, threshold)."""
    with dataset_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    threshold = float(payload["_metadata"].get("pass_threshold", 1.0))
    results = [_evaluate_case(case) for case in payload["cases"]]
    score = sum(1 for r in results if r.passed) / max(1, len(results))
    return results, score, threshold


def main() -> int:
    results, score, threshold = run_golden_eval()
    passed_count = sum(1 for r in results if r.passed)
    print(f"Golden Dataset Evaluation: {passed_count}/{len(results)} passed ({score:.1%})")
    for res in results:
        marker = "PASS" if res.passed else "FAIL"
        print(f"  [{marker}] {res.case_id} ({res.category}): {res.detail}")
    if score < threshold:
        print(f"ERROR: Score {score:.1%} is below pass_threshold {threshold:.1%}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
