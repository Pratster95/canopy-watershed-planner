"""Tests for persistent SQLite memory, history compaction, and async consolidation."""

from __future__ import annotations

from pathlib import Path

import pytest

from canopy_watershed_planner.memory.async_consolidation import AsyncMemoryConsolidator
from canopy_watershed_planner.memory.compaction import compact_turn_history
from canopy_watershed_planner.memory.knowledge_store import KnowledgeMemoryStore


def test_knowledge_store_persists_across_instances(tmp_path: Path) -> None:
    db_file = tmp_path / "persist.db"
    store1 = KnowledgeMemoryStore(db_file, seed_defaults=True)
    initial_count = store1.count()
    assert initial_count == 3

    store1.add_memory(
        topic="Mesa Flats mulch vendor note",
        summary="Use reclaimed cedar mulch on VV-MF-202 to cut evaporation by 25%.",
        tags=["mesa-flats", "mulch"],
    )

    # Re-open fresh connection to prove durability across restarts.
    store2 = KnowledgeMemoryStore(db_file, seed_defaults=True)
    assert store2.count() == initial_count + 1
    hits = store2.search("reclaimed cedar mulch Mesa Flats", top_k=2)
    assert hits and "Mesa Flats" in hits[0].topic


def test_compact_turn_history_reduces_tokens_and_redacts_pii() -> None:
    long_chunk = "Veridian Valley drought planning analysis for Suncrest transit plaza. " * 12
    messages = [
        {"role": "user", "content": f"Turn {i}: contact user{i}@example.com. {long_chunk}"}
        for i in range(10)
    ]
    result = compact_turn_history(messages, max_tokens=200, keep_recent=3, overlap=1)
    assert result.was_compacted is True
    assert result.dropped_count == 7
    assert len(result.compacted_messages) == 4  # 1 summary + 3 recent
    assert result.tokens_after < result.tokens_before
    summary_text = result.compacted_messages[0]["content"]
    assert "user0@example.com" not in summary_text
    assert "[REDACTED_EMAIL]" in summary_text


@pytest.mark.asyncio
async def test_async_memory_consolidator_runs_in_background_and_scrubs(tmp_path: Path) -> None:
    store = KnowledgeMemoryStore(tmp_path / "async_mem.db", seed_defaults=False)
    consolidator = AsyncMemoryConsolidator(store=store)

    task = consolidator.schedule_consolidation(
        session_id="sess-async-42",
        state_snapshot={
            "draft_plan": "Plant 50 Desert Willows at VV-SC-101; email ops@example.com for gate key."
        },
    )
    assert task is not None
    await consolidator.flush(timeout_seconds=5.0)
    assert consolidator.completed_count == 1
    assert store.count() == 1

    hits = store.search("Desert Willows VV-SC-101", top_k=1)
    assert hits
    assert "ops@example.com" not in hits[0].summary
    assert "[REDACTED_EMAIL]" in hits[0].summary
