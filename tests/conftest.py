"""Shared pytest fixtures for isolated, offline, synthetic-data testing."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from canopy_watershed_planner.memory.knowledge_store import (
    KnowledgeMemoryStore,
    set_knowledge_store,
)
from canopy_watershed_planner.observability.redaction import configure_redactor


@dataclass
class FakeToolConfirmation:
    confirmed: bool
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class FakeToolContext:
    agent_name: str = "executive_action_agent"
    invocation_id: str = "inv-test-001"
    session_id: str = "sess-test-001"
    state: dict[str, Any] = field(default_factory=dict)
    tool_confirmation: FakeToolConfirmation | None = None
    confirmation_requests: list[dict[str, Any]] = field(default_factory=list)

    def request_confirmation(self, *, hint: str, payload: dict[str, Any]) -> None:
        self.confirmation_requests.append({"hint": hint, "payload": payload})


@pytest.fixture(autouse=True)
def isolated_memory_store(tmp_path: Path) -> KnowledgeMemoryStore:
    """Provide a fresh SQLite knowledge memory store for every test."""
    configure_redactor(backend="regex")
    store = KnowledgeMemoryStore(tmp_path / "test_memory.db", seed_defaults=True)
    set_knowledge_store(store)
    yield store
    set_knowledge_store(None)
