"""Factories for ADK persistent session and long-term memory services."""

from __future__ import annotations

from typing import Any

from canopy_watershed_planner.config import Settings
from canopy_watershed_planner.observability.logging import get_logger, log_event


def build_session_service(settings: Settings) -> Any:
    """Create a persistent ADK session service.

    - Default (local): ``DatabaseSessionService`` backed by SQLite
      (``sqlite+aiosqlite:///./.data/sessions.db``) so sessions survive restarts
      with zero cloud project required.
    - Optional (personal GCP): ``VertexAiSessionService`` when
      ``ENABLE_VERTEX_MEMORY_BANK=true`` and a personal project + Agent Engine ID
      are configured.
    """
    logger = get_logger("memory.session_store")
    settings.ensure_local_data_dirs()

    if (
        settings.app_env == "gcp"
        and settings.enable_vertex_memory_bank
        and settings.effective_project_id
        and settings.vertex_agent_engine_id
    ):
        try:  # pragma: no cover - requires live personal GCP Vertex AI project
            from google.adk.sessions import VertexAiSessionService

            log_event(
                logger,
                "session_service.initialized",
                backend="vertex_ai",
                location=settings.google_cloud_location,
            )
            return VertexAiSessionService(
                project=settings.effective_project_id,
                location=settings.google_cloud_location,
                agent_engine_id=settings.vertex_agent_engine_id,
            )
        except Exception as exc:
            log_event(
                logger,
                "session_service.vertex_fallback",
                error=str(exc),
                fallback="database",
            )

    from google.adk.sessions import DatabaseSessionService

    log_event(
        logger,
        "session_service.initialized",
        backend="database",
        dialect=settings.session_db_url.split("://", 1)[0],
    )
    return DatabaseSessionService(db_url=settings.session_db_url)


def build_adk_memory_service(settings: Settings) -> Any:
    """Create an ADK ``BaseMemoryService`` implementation.

    Uses ``InMemoryMemoryService`` locally (paired with our durable SQLite
    ``KnowledgeMemoryStore``), or ``VertexAiMemoryBankService`` when enabled in
    a personal/sandbox GCP project.
    """
    logger = get_logger("memory.adk_memory")
    if (
        settings.app_env == "gcp"
        and settings.enable_vertex_memory_bank
        and settings.effective_project_id
        and settings.vertex_agent_engine_id
    ):
        try:  # pragma: no cover - requires live personal GCP Vertex AI project
            from google.adk.memory import VertexAiMemoryBankService

            log_event(logger, "memory_service.initialized", backend="vertex_ai_memory_bank")
            return VertexAiMemoryBankService(
                project=settings.effective_project_id,
                location=settings.google_cloud_location,
                agent_engine_id=settings.vertex_agent_engine_id,
            )
        except Exception as exc:
            log_event(
                logger,
                "memory_service.vertex_fallback",
                error=str(exc),
                fallback="in_memory",
            )

    from google.adk.memory import InMemoryMemoryService

    log_event(logger, "memory_service.initialized", backend="in_memory_plus_sqlite")
    return InMemoryMemoryService()
