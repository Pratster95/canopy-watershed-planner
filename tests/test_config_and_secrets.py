"""Tests for configuration defaults, model routing, and secure secret loading."""

from __future__ import annotations

import pytest

from canopy_watershed_planner.config import Settings
from canopy_watershed_planner.secrets import SecretConfigurationError, get_secret, is_placeholder


def test_default_settings_use_local_mode_and_dual_model_routing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("MODEL_FAST", raising=False)
    monkeypatch.delenv("MODEL_PLANNING", raising=False)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.app_env == "local"
    assert settings.effective_project_id is None
    assert "flash" in settings.models.fast_model
    assert "pro" in settings.models.planning_model
    assert settings.models.fast_model != settings.models.planning_model


def test_placeholder_detection_and_missing_required_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    get_secret.cache_clear()
    monkeypatch.setenv("TEST_SYNTH_SECRET", "your-public-gemini-api-key-here")
    assert is_placeholder("your-public-gemini-api-key-here")
    assert is_placeholder("your-gcp-project-id")
    assert get_secret(env_var="TEST_SYNTH_SECRET", required=False) is None

    get_secret.cache_clear()
    with pytest.raises(SecretConfigurationError):
        get_secret(env_var="TEST_SYNTH_SECRET", required=True)


def test_secret_manager_backend_rejects_placeholder_project() -> None:
    get_secret.cache_clear()
    with pytest.raises(SecretConfigurationError):
        get_secret(
            env_var="GOOGLE_API_KEY",
            secret_name="canopy-planner-gemini-api-key",
            backend="secret_manager",
            project_id="your-gcp-project-id",
            required=True,
        )
