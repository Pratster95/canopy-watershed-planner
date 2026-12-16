"""Non-blocking asynchronous background memory consolidation worker.

Expensive memory extraction and persistence run in background ``asyncio.Task``s
so user-facing turns return immediately without blocking. Every payload is
scrubbed for PII before writing to the durable ``KnowledgeMemoryStore``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from canopy_watershed_planner.memory.knowledge_store import (
    KnowledgeMemoryStore,
    get_knowledge_store,
)
from canopy_watershed_planner.observability.logging import get_logger, log_event
from canopy_watershed_planner.observability.redaction import redact_text

_TRACKED_STATE_KEYS = ("draft_plan", "review_result", "last_action_summary")


class AsyncMemoryConsolidator:
    """Schedules background consolidation of completed planning turns."""

    def __init__(
        self,
        *,
        store: KnowledgeMemoryStore | None = None,
        adk_memory_service: Any = None,
    ) -> None:
        self._store = store
        self._adk_memory_service = adk_memory_service
        self._logger = get_logger("memory.async_consolidation")
        self._pending_tasks: set[asyncio.Task[None]] = set()
        self.completed_count: int = 0

    @property
    def store(self) -> KnowledgeMemoryStore:
        return self._store if self._store is not None else get_knowledge_store()

    def schedule_consolidation(
        self,
        *,
        session_id: str,
        state_snapshot: dict[str, Any],
    ) -> asyncio.Task[None] | None:
        """Fire-and-forget consolidation if an asyncio event loop is running."""
        relevant = {
            key: state_snapshot[key]
            for key in _TRACKED_STATE_KEYS
            if state_snapshot.get(key) not in (None, "", {})
        }
        if not relevant:
            return None

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            log_event(
                self._logger,
                "memory.consolidation_skipped_no_loop",
                level=logging.DEBUG,
                session_id=session_id,
            )
            return None

        task = loop.create_task(
            self._consolidate(session_id=session_id, relevant_state=relevant),
            name=f"memory-consolidate-{session_id}",
        )
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        log_event(
            self._logger,
            "memory.consolidation_scheduled",
            session_id=session_id,
            state_keys=sorted(relevant.keys()),
            pending_tasks=len(self._pending_tasks),
        )
        return task

    async def _consolidate(self, *, session_id: str, relevant_state: dict[str, Any]) -> None:
        """Run off-thread SQLite write so the event loop stays responsive."""
        try:
            parts: list[str] = []
            tags = ["consolidated", "session-summary"]
            for key, value in relevant_state.items():
                serialized = (
                    value
                    if isinstance(value, str)
                    else json.dumps(value, default=str, ensure_ascii=False)
                )
                clipped = serialized[:450] + ("..." if len(serialized) > 450 else "")
                parts.append(f"{key}: {redact_text(clipped)}")
                tags.append(key.replace("_", "-"))

            summary = " | ".join(parts)
            topic = f"Consolidated planning state for session {session_id}"
            await asyncio.to_thread(
                self.store.add_memory,
                topic=topic,
                summary=summary,
                tags=tags,
                source="async_consolidation",
                session_id=session_id,
            )
            self.completed_count += 1
            log_event(
                self._logger,
                "memory.consolidation_completed",
                session_id=session_id,
                completed_count=self.completed_count,
            )
        except Exception as exc:
            log_event(
                self._logger,
                "memory.consolidation_failed",
                level=logging.ERROR,
                session_id=session_id,
                error=str(exc),
            )

    async def schedule_adk_session_sync(self, session: Any) -> asyncio.Task[None] | None:
        """Persist a completed ADK session into the configured ADK MemoryService asynchronously."""
        if self._adk_memory_service is None or session is None:
            return None

        async def _sync() -> None:
            try:
                await self._adk_memory_service.add_session_to_memory(session)
                log_event(
                    self._logger,
                    "memory.adk_session_synced",
                    session_id=str(getattr(session, "id", "unknown")),
                )
            except Exception as exc:
                log_event(
                    self._logger,
                    "memory.adk_session_sync_failed",
                    level=logging.WARNING,
                    error=str(exc),
                )

        task = asyncio.create_task(_sync(), name="adk-session-memory-sync")
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        return task

    async def flush(self, *, timeout_seconds: float = 5.0) -> None:
        """Await all in-flight background consolidation tasks (for clean shutdown/tests)."""
        if not self._pending_tasks:
            return
        await asyncio.wait_for(
            asyncio.gather(*list(self._pending_tasks), return_exceptions=True),
            timeout=timeout_seconds,
        )
