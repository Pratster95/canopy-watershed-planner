"""Persistent SQLite-backed vector-style memory and planning knowledge store.

Stores planning decisions, drought notes, and consolidated session summaries in
a durable SQLite database with lightweight cosine-similarity retrieval over
normalized TF-IDF token vectors (zero external database or cloud project
required). Every write is scrubbed through the active PII redactor first.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from canopy_watershed_planner.observability.redaction import redact_structure, redact_text

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "were",
        "have",
        "has",
        "are",
        "was",
        "will",
        "shall",
        "must",
        "not",
        "but",
        "all",
        "any",
        "can",
    }
)

_SEED_MEMORIES: list[dict[str, Any]] = [
    {
        "memory_id": "MEM-SEED-001",
        "topic": "Suncrest heat-island equity mandate (synthetic)",
        "summary": (
            "In the synthetic 2025 Veridian Valley Urban Forestry Charter, the Parks Board "
            "prioritized Suncrest and Mesa Flats for at least 60% of annual sapling funding "
            "due to canopy coverage below 12% and heat anomalies above 4.0 C."
        ),
        "tags": ["equity", "suncrest", "mesa-flats", "charter", "synthetic"],
        "source": "seed_synthetic",
    },
    {
        "memory_id": "MEM-SEED-002",
        "topic": "Utility-line clearance lesson learned (synthetic)",
        "summary": (
            "Earlier synthetic street-tree plantings along Suncrest East Transit Plaza "
            "(VV-SC-101) flagged overhead power lines; future plantings there must be "
            "compact utility-line-safe native species such as Desert Willow or Western Redbud."
        ),
        "tags": ["vv-sc-101", "utility-lines", "species", "suncrest", "synthetic"],
        "source": "seed_synthetic",
    },
    {
        "memory_id": "MEM-SEED-003",
        "topic": "Stage 2 drought reclaimed-water preference (synthetic)",
        "summary": (
            "During Stage 2 Drought Warning, synthetic watershed guidance directs crews to "
            "prefer parcels with reclaimed drip irrigation (e.g., VV-SC-101 and VV-OB-405) "
            "and require high or very_high drought tolerance for non-riparian plantings."
        ),
        "tags": ["drought", "stage-2", "reclaimed-water", "ordinance", "synthetic"],
        "source": "seed_synthetic",
    },
]


def _tokenize(text: str) -> list[str]:
    return [tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in _STOPWORDS]


def _term_vector(text: str) -> dict[str, float]:
    counts = Counter(_tokenize(text))
    if not counts:
        return {}
    total = float(sum(counts.values()))
    return {term: 1.0 + math.log(freq / total + 1.0) for term, freq in counts.items()}


def _cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    common = set(vec_a).intersection(vec_b)
    if not common:
        return 0.0
    dot = sum(vec_a[t] * vec_b[t] for t in common)
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


@dataclass(frozen=True)
class MemoryHit:
    """Single retrieved record from the persistent memory store."""

    memory_id: str
    topic: str
    summary: str
    tags: list[str]
    source: str
    created_at: str
    score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "topic": self.topic,
            "summary": self.summary,
            "tags": self.tags,
            "source": self.source,
            "created_at": self.created_at,
            "relevance_score": round(self.score, 4),
        }


class KnowledgeMemoryStore:
    """Durable SQLite store supporting PII-safe writes and vector-similarity lookup."""

    def __init__(self, db_path: str | Path, *, seed_defaults: bool = True) -> None:
        self.db_path = Path(db_path).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        if seed_defaults:
            self._seed_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    memory_id TEXT PRIMARY KEY,
                    topic TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    vector_json TEXT NOT NULL,
                    source TEXT NOT NULL,
                    session_id TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_memories_created_at ON memories(created_at DESC)"
            )

    def _seed_if_empty(self) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM memories").fetchone()
            if row and row["cnt"] > 0:
                return
        for item in _SEED_MEMORIES:
            self.add_memory(
                topic=item["topic"],
                summary=item["summary"],
                tags=item["tags"],
                source=item["source"],
                memory_id=item["memory_id"],
            )

    def add_memory(
        self,
        *,
        topic: str,
        summary: str,
        tags: list[str] | None = None,
        source: str = "agent",
        session_id: str | None = None,
        memory_id: str | None = None,
    ) -> dict[str, Any]:
        """Redact PII and persist a new memory record with its sparse term vector."""
        clean_topic = redact_text(topic.strip())
        clean_summary = redact_text(summary.strip())
        clean_tags = [str(t).strip().lower() for t in redact_structure(tags or []) if str(t).strip()]
        record_id = memory_id or f"MEM-{uuid.uuid4().hex[:10].upper()}"
        created_at = datetime.now(UTC).isoformat()
        combined_text = f"{clean_topic} {' '.join(clean_tags)} {clean_summary}"
        vector = _term_vector(combined_text)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO memories
                    (memory_id, topic, summary, tags_json, vector_json, source, session_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    clean_topic,
                    clean_summary,
                    json.dumps(clean_tags),
                    json.dumps(vector),
                    source,
                    session_id,
                    created_at,
                ),
            )

        return {
            "memory_id": record_id,
            "topic": clean_topic,
            "summary": clean_summary,
            "tags": clean_tags,
            "source": source,
            "created_at": created_at,
        }

    def search(self, query: str, *, top_k: int = 3) -> list[MemoryHit]:
        """Retrieve the top-k memories ranked by cosine similarity and tag boost."""
        query_vec = _term_vector(query)
        query_tokens = set(_tokenize(query))
        if not query_vec:
            return []

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT memory_id, topic, summary, tags_json, vector_json, source, created_at FROM memories"
            ).fetchall()

        hits: list[MemoryHit] = []
        for row in rows:
            doc_vec = json.loads(row["vector_json"])
            tags = json.loads(row["tags_json"])
            sim = _cosine_similarity(query_vec, doc_vec)
            tag_overlap = sum(1 for tag in tags if tag in query_tokens)
            score = sim + 0.08 * tag_overlap
            if score > 0.0:
                hits.append(
                    MemoryHit(
                        memory_id=row["memory_id"],
                        topic=row["topic"],
                        summary=row["summary"],
                        tags=tags,
                        source=row["source"],
                        created_at=row["created_at"],
                        score=score,
                    )
                )

        hits.sort(key=lambda item: (item.score, item.created_at), reverse=True)
        return hits[:top_k]

    def count(self) -> int:
        """Return total number of stored memory records."""
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM memories").fetchone()
            return int(row["cnt"]) if row else 0


_STORE_SINGLETON: KnowledgeMemoryStore | None = None


def get_knowledge_store(db_path: str | Path | None = None) -> KnowledgeMemoryStore:
    """Return the active persistent ``KnowledgeMemoryStore`` singleton."""
    global _STORE_SINGLETON
    if db_path is not None:
        resolved = Path(db_path).expanduser().resolve()
        if _STORE_SINGLETON is None or _STORE_SINGLETON.db_path != resolved:
            _STORE_SINGLETON = KnowledgeMemoryStore(resolved)
        return _STORE_SINGLETON

    if _STORE_SINGLETON is None:
        from canopy_watershed_planner.config import get_settings

        settings = get_settings()
        settings.ensure_local_data_dirs()
        _STORE_SINGLETON = KnowledgeMemoryStore(settings.knowledge_db_path)
    return _STORE_SINGLETON


def set_knowledge_store(store: KnowledgeMemoryStore | None) -> None:
    """Override the singleton store (primarily for isolated unit tests)."""
    global _STORE_SINGLETON
    _STORE_SINGLETON = store
