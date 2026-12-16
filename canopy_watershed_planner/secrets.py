"""Secure secret retrieval with zero hardcoded credentials.

Supports two backends:
- ``env`` (default): reads from process environment variables (or local ``.env``
  loaded by ``config.py``). Requires no cloud project.
- ``secret_manager``: reads from Google Cloud Secret Manager when deploying to a
  **personal/sandbox** Google Cloud project (never commit credentials or use
  internal projects).
"""

from __future__ import annotations

import os
from functools import lru_cache

PLACEHOLDER_VALUES = frozenset(
    {
        "",
        "your-public-gemini-api-key-here",
        "your-gcp-project-id",
        "CHANGE_ME",
        "REPLACE_ME",
    }
)


class SecretConfigurationError(RuntimeError):
    """Raised when a required secret is missing or cannot be loaded."""


def is_placeholder(value: str | None) -> bool:
    """Return True if a secret/config value is empty or an unedited placeholder."""
    if value is None:
        return True
    return value.strip() in PLACEHOLDER_VALUES


@lru_cache(maxsize=32)
def get_secret(
    *,
    env_var: str,
    secret_name: str | None = None,
    backend: str = "env",
    project_id: str | None = None,
    version: str = "latest",
    required: bool = False,
) -> str | None:
    """Retrieve a secret without ever logging or hardcoding its value.

    Args:
        env_var: Environment variable name used when ``backend == "env"`` or as
            a fallback.
        secret_name: Secret Manager secret ID used when
            ``backend == "secret_manager"``.
        backend: Either ``"env"`` or ``"secret_manager"``.
        project_id: Google Cloud project ID (required only for Secret Manager).
        version: Secret version identifier in Secret Manager.
        required: If True, raises ``SecretConfigurationError`` with actionable
            setup steps when unavailable.

    Returns:
        The secret string, or ``None`` if optional and unset.
    """
    value: str | None = None

    if backend == "secret_manager":
        if is_placeholder(project_id):
            raise SecretConfigurationError(
                "SECRETS_BACKEND=secret_manager requires GOOGLE_CLOUD_PROJECT to be "
                "set to your personal/sandbox GCP project ID."
            )
        if not secret_name:
            raise SecretConfigurationError(
                f"secret_name must be provided when reading {env_var} from Secret Manager."
            )
        try:
            from google.cloud import secretmanager  # type: ignore[import-not-found]
        except ImportError as exc:
            raise SecretConfigurationError(
                "google-cloud-secret-manager is not installed. Run "
                "`uv sync --extra gcp` (or `pip install '.[gcp]'`), or set "
                "SECRETS_BACKEND=env for local development."
            ) from exc

        client = secretmanager.SecretManagerServiceClient()
        resource = f"projects/{project_id}/secrets/{secret_name}/versions/{version}"
        try:
            response = client.access_secret_version(request={"name": resource})
            value = response.payload.data.decode("utf-8").strip()
        except Exception as exc:  # pragma: no cover - requires live GCP API
            raise SecretConfigurationError(
                f"Failed to access Secret Manager resource '{resource}'. Verify IAM "
                "role `roles/secretmanager.secretAccessor` on your runtime service "
                "account and confirm the secret version exists."
            ) from exc
    elif backend == "env":
        raw = os.getenv(env_var)
        value = None if is_placeholder(raw) else raw.strip() if raw else None
    else:
        raise SecretConfigurationError(
            f"Unsupported SECRETS_BACKEND '{backend}'. Expected 'env' or 'secret_manager'."
        )

    if required and is_placeholder(value):
        raise SecretConfigurationError(
            f"Required secret '{env_var}' is not configured. Copy `.env.example` "
            f"to `.env` and set `{env_var}`, or enable Secret Manager in a "
            "personal/sandbox GCP project."
        )
    return value
