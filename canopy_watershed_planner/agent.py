"""Multi-agent ADK architecture for the Canopy & Watershed Planner.

Architecture overview:
    canopy_watershed_coordinator (LlmAgent, fast_model)
    ├── reforestation_and_drought_pipeline (SequentialAgent)
    │   ├── parallel_field_scout (ParallelAgent)
    │   │   ├── parcel_and_heat_scout (LlmAgent, fast_model)
    │   │   └── watershed_and_ordinance_scout (LlmAgent, fast_model)
    │   ├── ecological_and_budget_planner (LlmAgent, planning_model)
    │   └── equity_and_policy_reviewer (LlmAgent, fast_model, output_schema=PlanReviewResult)
    ├── resident_rebate_intake_agent (LlmAgent, fast_model)
    └── executive_action_agent (LlmAgent, planning_model, HITL-gated FunctionTools)

Wrapped in an ADK ``App`` with:
- ``EventsCompactionConfig`` (sliding-window history summarization)
- Optional ``ContextCacheConfig``
- ``ResumabilityConfig(is_resumable=True)`` (for pausing/resuming HITL confirmations)
- ``CanopyGuardrailsPlugin`` (prompt injection, ecological policy, budget caps, self-eval)
- ``ObservabilityPlugin`` (OpenTelemetry spans, intent-vs-outcome JSON logs, async memory hook)
"""

from __future__ import annotations

from typing import Any

from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent
from google.adk.apps import App, ResumabilityConfig
from google.adk.tools import FunctionTool

from canopy_watershed_planner.config import Settings, get_settings
from canopy_watershed_planner.guardrails.plugin import CanopyGuardrailsPlugin
from canopy_watershed_planner.memory.async_consolidation import AsyncMemoryConsolidator
from canopy_watershed_planner.memory.compaction import (
    build_context_cache_config,
    build_events_compaction_config,
)
from canopy_watershed_planner.models import PlanReviewResult
from canopy_watershed_planner.observability.logging import configure_logging
from canopy_watershed_planner.observability.plugin import ObservabilityPlugin
from canopy_watershed_planner.observability.redaction import configure_redactor
from canopy_watershed_planner.observability.tracing import configure_tracing
from canopy_watershed_planner.prompts import (
    COORDINATOR_INSTRUCTION,
    ECOLOGICAL_PLANNER_INSTRUCTION,
    EXECUTIVE_ACTION_INSTRUCTION,
    PARCEL_SCOUT_INSTRUCTION,
    REBATE_INTAKE_INSTRUCTION,
    REVIEWER_INSTRUCTION,
    WATERSHED_SCOUT_INSTRUCTION,
)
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


def bootstrap_runtime(settings: Settings) -> None:
    """Initialize logging, PII redaction, and OpenTelemetry tracing."""
    settings.hydrate_runtime_secrets(require_api_key=False)
    configure_redactor(
        backend=settings.pii_redaction_backend,
        project_id=settings.effective_project_id,
    )
    configure_logging(level=settings.log_level, log_format=settings.log_format)
    configure_tracing(
        service_name=settings.otel_service_name,
        exporter_mode=settings.otel_exporter,
        otlp_endpoint=settings.otel_exporter_otlp_endpoint,
        project_id=settings.effective_project_id,
    )


def build_root_agent(settings: Settings | None = None) -> LlmAgent:
    """Construct the multi-agent hierarchy with strategic Flash/Pro model routing."""
    cfg = settings or get_settings()

    parcel_scout = LlmAgent(
        name="parcel_and_heat_scout",
        model=cfg.models.fast_model,
        description="Discovers and ranks candidate municipal planting parcels by heat and equity.",
        instruction=PARCEL_SCOUT_INSTRUCTION,
        tools=[
            lookup_candidate_planting_parcels,
            evaluate_parcel_equity_priority,
        ],
        output_key="parcel_findings",
    )

    watershed_scout = LlmAgent(
        name="watershed_and_ordinance_scout",
        model=cfg.models.fast_model,
        description="Checks synthetic reservoir levels, drought stage rules, and prior planning memory.",
        instruction=WATERSHED_SCOUT_INSTRUCTION,
        tools=[
            get_watershed_drought_status,
            retrieve_drought_ordinance_rules,
            search_planning_memory_store,
        ],
        output_key="watershed_findings",
    )

    parallel_scout_stage = ParallelAgent(
        name="parallel_field_scout",
        description="Runs parcel and watershed scouting concurrently to minimize latency.",
        sub_agents=[parcel_scout, watershed_scout],
    )

    ecological_planner = LlmAgent(
        name="ecological_and_budget_planner",
        model=cfg.models.planning_model,
        description="Synthesizes a native reforestation and budget plan using deep reasoning.",
        instruction=ECOLOGICAL_PLANNER_INSTRUCTION,
        tools=[
            recommend_native_tree_species,
            estimate_reforestation_budget_and_impact,
            record_planning_decision_note,
        ],
        output_key="draft_plan",
    )

    equity_reviewer = LlmAgent(
        name="equity_and_policy_reviewer",
        model=cfg.models.fast_model,
        description="Performs structured self-evaluation of drought, equity, budget, and safety rules.",
        instruction=REVIEWER_INSTRUCTION,
        output_schema=PlanReviewResult,
        output_key="review_result",
    )

    reforestation_pipeline = SequentialAgent(
        name="reforestation_and_drought_pipeline",
        description=(
            "End-to-end sequential workflow for drought-aware urban reforestation planning: "
            "parallel field scouting -> ecological & budget planning -> structured self-eval review."
        ),
        sub_agents=[parallel_scout_stage, ecological_planner, equity_reviewer],
    )

    rebate_intake_agent = LlmAgent(
        name="resident_rebate_intake_agent",
        model=cfg.models.fast_model,
        description="Looks up synthetic resident tree-planting rebate applications with PII redaction.",
        instruction=REBATE_INTAKE_INSTRUCTION,
        tools=[
            lookup_resident_rebate_application,
            search_planning_memory_store,
        ],
    )

    hitl_enabled = cfg.require_hitl_confirmation
    executive_action_agent = LlmAgent(
        name="executive_action_agent",
        model=cfg.models.planning_model,
        description=(
            "Prepares and executes HITL-gated high-stakes municipal actions: "
            "drought irrigation restrictions and sapling purchase orders."
        ),
        instruction=EXECUTIVE_ACTION_INSTRUCTION,
        tools=[
            estimate_reforestation_budget_and_impact,
            retrieve_drought_ordinance_rules,
            FunctionTool(
                enact_drought_irrigation_restriction,
                require_confirmation=hitl_enabled,
            ),
            FunctionTool(
                submit_sapling_purchase_order,
                require_confirmation=hitl_enabled,
            ),
        ],
    )

    coordinator = LlmAgent(
        name="canopy_watershed_coordinator",
        model=cfg.models.fast_model,
        description="Coordinator for Veridian Valley drought management and urban reforestation.",
        instruction=COORDINATOR_INSTRUCTION,
        tools=[search_planning_memory_store],
        sub_agents=[
            reforestation_pipeline,
            rebate_intake_agent,
            executive_action_agent,
        ],
    )
    return coordinator


def create_app(
    settings: Settings | None = None,
    *,
    memory_consolidator: AsyncMemoryConsolidator | None = None,
) -> App:
    """Create the configured ADK ``App`` with compaction, resumability, and plugins."""
    cfg = settings or get_settings()
    bootstrap_runtime(cfg)
    agent = build_root_agent(cfg)
    consolidator = memory_consolidator or AsyncMemoryConsolidator()

    app_kwargs: dict[str, Any] = {
        "name": cfg.app_name,
        "root_agent": agent,
        "resumability_config": ResumabilityConfig(is_resumable=True),
        "events_compaction_config": build_events_compaction_config(cfg),
        "plugins": [
            CanopyGuardrailsPlugin(max_single_po_usd=cfg.max_single_po_usd),
            ObservabilityPlugin(
                memory_consolidator=consolidator,
                root_agent_name=agent.name,
            ),
        ],
    }
    cache_cfg = build_context_cache_config(cfg)
    if cache_cfg is not None:
        app_kwargs["context_cache_config"] = cache_cfg

    return App(**app_kwargs)


# Module-level exports discovered automatically by `adk web`, `adk run`, and `adk eval`.
app = create_app()
root_agent = app.root_agent
