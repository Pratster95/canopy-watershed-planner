"""Tools for querying and recording durable, PII-scrubbed planning memories."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from canopy_watershed_planner.memory.knowledge_store import get_knowledge_store
from canopy_watershed_planner.models import (
    RecordDecisionInput,
    SearchMemoryInput,
    ToolErrorResponse,
)


def search_planning_memory_store(query: str, top_k: int = 3) -> dict[str, Any]:
    """Search persistent Veridian Valley planning memory for past decisions and lessons.

    Retrieves prior charter mandates, utility-line lessons learned, drought guidance,
    and consolidated session notes using cosine similarity over normalized term vectors.

    Args:
        query: Natural-language search query (e.g., ``"Suncrest utility lines"``).
        top_k: Maximum number of relevant memory records to return (1 to 10).

    Returns:
        A dict containing ``status``, ``query``, ``total_hits``, and ``memories``, or
        ``ToolErrorResponse`` if validation fails.
    """
    try:
        params = SearchMemoryInput(query=query, top_k=top_k)
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_MEMORY_QUERY",
            message=f"Invalid memory search query: {exc.errors()[0]['msg']}",
            recovery_instructions="Provide a query with at least 2 characters and top_k 1-10.",
        ).model_dump()

    store = get_knowledge_store()
    hits = store.search(params.query, top_k=params.top_k)
    return {
        "status": "ok",
        "query": params.query,
        "total_hits": len(hits),
        "memories": [h.to_dict() for h in hits],
    }


def record_planning_decision_note(
    topic: str,
    summary: str,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Persist a planning decision or rationale note into the durable memory store.

    All text is automatically scrubbed for PII before being written to SQLite.

    Args:
        topic: Concise topic label (3 to 120 characters).
        summary: Key decision rationale, parcel IDs, and constraints (10 to 1500 chars).
        tags: Optional list of up to 8 short search tags.

    Returns:
        A dict with ``status="ok"`` and the stored (redacted) memory record, or
        ``ToolErrorResponse`` if validation fails.
    """
    try:
        params = RecordDecisionInput(topic=topic, summary=summary, tags=tags or [])
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_MEMORY_NOTE",
            message=f"Invalid planning decision note: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Provide a topic (3-120 chars), summary (10-1500 chars), and up to 8 tags."
            ),
        ).model_dump()

    store = get_knowledge_store()
    saved = store.add_memory(
        topic=params.topic,
        summary=params.summary,
        tags=params.tags,
        source="tool_record_decision",
    )
    return {"status": "ok", "memory": saved}
