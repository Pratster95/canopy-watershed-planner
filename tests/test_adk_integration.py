"""Integration checks verifying the ADK App, multi-agent hierarchy, and plugins."""

from __future__ import annotations

import pytest

google_adk = pytest.importorskip("google.adk")

from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent  # noqa: E402
from google.adk.tools import FunctionTool  # noqa: E402

from canopy_watershed_planner.agent import create_app  # noqa: E402
from canopy_watershed_planner.config import Settings  # noqa: E402


def test_adk_app_wiring_and_multi_agent_hierarchy(tmp_path) -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="local",
        session_db_url=f"sqlite+aiosqlite:///{tmp_path / 'sessions.db'}",
        knowledge_db_path=str(tmp_path / "knowledge.db"),
        compaction_interval=4,
        compaction_overlap=1,
    )
    adk_app = create_app(settings)
    assert adk_app.name == "canopy_watershed_planner"
    assert adk_app.resumability_config is not None
    assert adk_app.resumability_config.is_resumable is True
    assert adk_app.events_compaction_config is not None
    assert adk_app.events_compaction_config.compaction_interval == 4
    assert len(adk_app.plugins) == 2

    root = adk_app.root_agent
    assert isinstance(root, LlmAgent)
    assert root.name == "canopy_watershed_coordinator"
    assert root.model == settings.models.fast_model

    sub_by_name = {sa.name: sa for sa in root.sub_agents}
    assert set(sub_by_name) == {
        "reforestation_and_drought_pipeline",
        "resident_rebate_intake_agent",
        "executive_action_agent",
    }

    pipeline = sub_by_name["reforestation_and_drought_pipeline"]
    assert isinstance(pipeline, SequentialAgent)
    assert isinstance(pipeline.sub_agents[0], ParallelAgent)
    planner = pipeline.sub_agents[1]
    reviewer = pipeline.sub_agents[2]
    assert isinstance(planner, LlmAgent) and planner.model == settings.models.planning_model
    assert isinstance(reviewer, LlmAgent) and reviewer.output_schema is not None

    exec_agent = sub_by_name["executive_action_agent"]
    assert isinstance(exec_agent, LlmAgent)
    confirm_tools = [
        t
        for t in exec_agent.tools
        if isinstance(t, FunctionTool)
        and (getattr(t, "require_confirmation", False) or getattr(t, "_require_confirmation", False))
    ]
    assert len(confirm_tools) == 2
