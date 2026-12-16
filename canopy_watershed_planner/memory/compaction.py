"""History compaction and optional context-caching builders.

Combines:
1. ADK native ``EventsCompactionConfig`` (sliding-window summarization triggered
   every ``compaction_interval`` invocations with ``overlap_size`` continuity).
2. Optional ADK ``ContextCacheConfig`` for caching repeated prompt prefixes.
3. A deterministic, pure-Python ``compact_turn_history`` helper used for offline
   budgeting and unit-testing context bloat management without calling an LLM.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from canopy_watershed_planner.config import Settings
from canopy_watershed_planner.observability.redaction import redact_text


def build_events_compaction_config(settings: Settings) -> Any:
    """Return an ADK ``EventsCompactionConfig`` for sliding-window summarization."""
    from google.adk.apps.app import EventsCompactionConfig

    return EventsCompactionConfig(
        compaction_interval=settings.compaction_interval,
        overlap_size=settings.compaction_overlap,
    )


def build_context_cache_config(settings: Settings) -> Any | None:
    """Return an ADK ``ContextCacheConfig`` when enabled via environment settings."""
    if not settings.enable_context_cache:
        return None
    from google.adk.agents.context_cache_config import ContextCacheConfig

    return ContextCacheConfig(
        min_tokens=2048,
        ttl_seconds=600,
        cache_intervals=5,
    )


def estimate_tokens(text: str) -> int:
    """Lightweight deterministic token estimator (~4 chars per token)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


@dataclass(frozen=True)
class CompactionResult:
    """Outcome of compacting a list of conversation turns."""

    compacted_messages: list[dict[str, str]]
    dropped_count: int
    tokens_before: int
    tokens_after: int
    was_compacted: bool


def compact_turn_history(
    messages: list[dict[str, str]],
    *,
    max_tokens: int = 1200,
    keep_recent: int = 4,
    overlap: int = 1,
) -> CompactionResult:
    """Condense older turns into a single redacted summary when over ``max_tokens``.

    Args:
        messages: Sequence of ``{"role": ..., "content": ...}`` dicts.
        max_tokens: Approximate token budget before compaction activates.
        keep_recent: Number of most-recent messages to preserve verbatim.
        overlap: Number of boundary messages included in the summary for continuity.
    """
    tokens_before = sum(estimate_tokens(m.get("content", "")) for m in messages)
    if len(messages) <= keep_recent or tokens_before <= max_tokens:
        return CompactionResult(
            compacted_messages=list(messages),
            dropped_count=0,
            tokens_before=tokens_before,
            tokens_after=tokens_before,
            was_compacted=False,
        )

    split_idx = max(1, len(messages) - keep_recent)
    older = messages[:split_idx]
    recent = messages[split_idx:]
    summary_source = messages[: min(len(messages), split_idx + overlap)]

    bullet_lines: list[str] = []
    for item in summary_source:
        role = item.get("role", "user")
        snippet = redact_text(item.get("content", "").replace("\n", " ").strip())
        if len(snippet) > 120:
            snippet = snippet[:117] + "..."
        bullet_lines.append(f"- {role}: {snippet}")

    summary_msg = {
        "role": "system",
        "content": (
            f"[Compacted summary of {len(older)} earlier turns (overlap={overlap})]\n"
            + "\n".join(bullet_lines)
        ),
    }
    compacted = [summary_msg, *recent]
    tokens_after = sum(estimate_tokens(m.get("content", "")) for m in compacted)
    return CompactionResult(
        compacted_messages=compacted,
        dropped_count=len(older),
        tokens_before=tokens_before,
        tokens_after=tokens_after,
        was_compacted=True,
    )
