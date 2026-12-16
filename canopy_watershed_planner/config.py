"""Application configuration and strategic model routing settings."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from canopy_watershed_planner.secrets import get_secret, is_placeholder

# Load local `.env` if present (never overrides already-exported env vars).
load_dotenv(override=False)


class ModelRoutingConfig(BaseModel):
    """Strategic model routing tiers separating fast triage from deep planning."""

    fast_model: str = Field(
        default="gemini-2.5-flash",
        description="Low-latency model for coordination, parallel data scouting, and structured review.",
    )
    planning_model: str = Field(
        default="gemini-2.5-pro",
        description="Higher-reasoning model for multi-constraint ecological/budget synthesis and executive action prep.",
    )


class Settings(BaseSettings):
    """Typed runtime settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "canopy_watershed_planner"
    app_env: Literal["local", "gcp"] = "local"

    # Model routing
    model_fast: str = "gemini-2.5-flash"
    model_planning: str = "gemini-2.5-pro"

    # Optional personal/sandbox GCP project settings (unused in local mode)
    google_genai_use_vertexai: bool = False
    google_cloud_project: str = "your-gcp-project-id"
    google_cloud_location: str = "us-central1"

    # Context & memory
    session_db_url: str = "sqlite+aiosqlite:///./.data/sessions.db"
    knowledge_db_path: str = "./.data/knowledge_memory.db"
    compaction_interval: int = Field(default=5, ge=2, le=50)
    compaction_overlap: int = Field(default=1, ge=0, le=10)
    enable_context_cache: bool = False
    enable_vertex_memory_bank: bool = False
    vertex_agent_engine_id: str = ""

    # Policy & budget guardrails (synthetic USD)
    max_single_po_usd: float = Field(default=50_000.0, gt=0)
    max_total_plan_budget_usd: float = Field(default=250_000.0, gt=0)
    require_hitl_confirmation: bool = True

    # Observability & PII redaction
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "text"] = "json"
    otel_service_name: str = "canopy-watershed-planner"
    otel_exporter: Literal["none", "console", "otlp", "cloud_trace"] = "none"
    otel_exporter_otlp_endpoint: str = ""
    pii_redaction_backend: Literal["regex", "cloud_dlp"] = "regex"

    # Secrets
    secrets_backend: Literal["env", "secret_manager"] = "env"
    gemini_api_key_secret_name: str = "canopy-planner-gemini-api-key"

    @property
    def models(self) -> ModelRoutingConfig:
        """Return resolved fast vs. planning model identifiers."""
        return ModelRoutingConfig(
            fast_model=self.model_fast,
            planning_model=self.model_planning,
        )

    @property
    def effective_project_id(self) -> str | None:
        """Return GCP project ID only when in gcp mode and not a placeholder."""
        if self.app_env != "gcp" or is_placeholder(self.google_cloud_project):
            return None
        return self.google_cloud_project.strip()

    def ensure_local_data_dirs(self) -> None:
        """Create parent directories for local SQLite databases if needed."""
        knowledge_parent = Path(self.knowledge_db_path).expanduser().resolve().parent
        knowledge_parent.mkdir(parents=True, exist_ok=True)
        if self.session_db_url.startswith("sqlite+aiosqlite:///"):
            raw_path = self.session_db_url.removeprefix("sqlite+aiosqlite:///")
            if raw_path and raw_path != ":memory:":
                Path(raw_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)

    def hydrate_runtime_secrets(self, *, require_api_key: bool = False) -> None:
        """Populate GOOGLE_API_KEY from configured secret backend when not using Vertex AI."""
        if self.google_genai_use_vertexai:
            return
        api_key = get_secret(
            env_var="GOOGLE_API_KEY",
            secret_name=self.gemini_api_key_secret_name,
            backend=self.secrets_backend,
            project_id=self.effective_project_id,
            required=require_api_key,
        )
        if api_key and not os.getenv("GOOGLE_API_KEY"):
            os.environ["GOOGLE_API_KEY"] = api_key


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()
