"""Active PII redaction for logging, memory persistence, and tool outputs.

Defaults to a fast, deterministic local regex/key-based scrubber (no cloud
project required). When ``PII_REDACTION_BACKEND=cloud_dlp`` is enabled with a
**personal/sandbox** Google Cloud project, uses Google Cloud Sensitive Data
Protection (Cloud DLP) with automatic fallback to local scrubbing if the API
is unavailable.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Any

# Regex patterns ordered from most specific to least specific.
_PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "API_KEY",
        re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
        "[REDACTED_SECRET]",
    ),
    (
        "EMAIL_ADDRESS",
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "SSN",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        "[REDACTED_SSN]",
    ),
    (
        "PHONE_NUMBER",
        re.compile(r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}\b"),
        "[REDACTED_PHONE]",
    ),
    (
        "STREET_ADDRESS",
        re.compile(
            r"\b\d{1,5}\s+[A-Z][A-Za-z0-9.\-']+(?:\s+[A-Z][A-Za-z0-9.\-']+){0,3}\s+"
            r"(?:Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Lane|Ln|Drive|Dr|Way|Court|Ct|Place|Pl|Parkway|Pkwy)\b",
            re.IGNORECASE,
        ),
        "[REDACTED_ADDRESS]",
    ),
]

_SENSITIVE_DICT_KEYS: dict[str, str] = {
    "applicant_name": "[REDACTED_PERSON]",
    "resident_name": "[REDACTED_PERSON]",
    "full_name": "[REDACTED_PERSON]",
    "name": "[REDACTED_PERSON]",
    "applicant_email": "[REDACTED_EMAIL]",
    "email": "[REDACTED_EMAIL]",
    "applicant_phone": "[REDACTED_PHONE]",
    "phone": "[REDACTED_PHONE]",
    "street_address": "[REDACTED_ADDRESS]",
    "address": "[REDACTED_ADDRESS]",
    "ssn": "[REDACTED_SSN]",
    "tax_id": "[REDACTED_TAX_ID]",
    "tax_id_last4": "[REDACTED_TAX_ID]",
    "api_key": "[REDACTED_SECRET]",
    "password": "[REDACTED_SECRET]",
    "token": "[REDACTED_SECRET]",
    "authorization": "[REDACTED_SECRET]",
}

# Keys that legitimately carry domain names (not people's names).
_SAFE_NAME_CONTEXT_KEYS = frozenset(
    {
        "site_name",
        "common_name",
        "scientific_name",
        "basin_name",
        "stage_name",
        "vendor_name",
        "species_name",
        "agent_name",
        "tool_name",
        "reservoir_id",
        "district",
    }
)


@dataclass(frozen=True)
class RedactionResult:
    """Result of scrubbing a string or structured object."""

    value: Any
    redaction_count: int
    backend_used: str


class PIIRedactor:
    """Configurable PII redactor supporting local regex and optional Cloud DLP."""

    def __init__(self, *, backend: str = "regex", project_id: str | None = None) -> None:
        self.backend = backend
        self.project_id = project_id
        self._dlp_client: Any = None
        if backend == "cloud_dlp" and project_id:
            try:
                from google.cloud import dlp_v2  # type: ignore[import-not-found]

                self._dlp_client = dlp_v2.DlpServiceClient()
            except Exception:
                # Gracefully fall back to deterministic local regex scrubbing.
                self._dlp_client = None

    def redact_text(self, text: str) -> RedactionResult:
        """Scrub PII tokens from a plain string."""
        if not text:
            return RedactionResult(value=text, redaction_count=0, backend_used="regex")

        if self._dlp_client is not None and self.project_id:
            try:  # pragma: no cover - requires live Cloud DLP API
                parent = f"projects/{self.project_id}/locations/global"
                inspect_config = {
                    "info_types": [
                        {"name": "EMAIL_ADDRESS"},
                        {"name": "PHONE_NUMBER"},
                        {"name": "PERSON_NAME"},
                        {"name": "STREET_ADDRESS"},
                        {"name": "US_SOCIAL_SECURITY_NUMBER"},
                    ]
                }
                deidentify_config = {
                    "info_type_transformations": {
                        "transformations": [
                            {"primitive_transformation": {"replace_with_info_type_config": {}}}
                        ]
                    }
                }
                response = self._dlp_client.deidentify_content(
                    request={
                        "parent": parent,
                        "inspect_config": inspect_config,
                        "deidentify_config": deidentify_config,
                        "item": {"value": text},
                    }
                )
                scrubbed = response.item.value
                # Run local regex pass too so API keys / local formats are always caught.
                local_res = self._redact_text_regex(scrubbed)
                dlp_hits = 1 if scrubbed != text else 0
                return RedactionResult(
                    value=local_res.value,
                    redaction_count=dlp_hits + local_res.redaction_count,
                    backend_used="cloud_dlp+regex",
                )
            except Exception:
                pass

        return self._redact_text_regex(text)

    @staticmethod
    def _redact_text_regex(text: str) -> RedactionResult:
        count = 0
        scrubbed = text
        for _label, pattern, replacement in _PII_PATTERNS:
            scrubbed, n = pattern.subn(replacement, scrubbed)
            count += n
        return RedactionResult(value=scrubbed, redaction_count=count, backend_used="regex")

    def redact_structure(self, payload: Any) -> RedactionResult:
        """Recursively scrub PII from dicts, lists, and strings without mutating input."""
        total = 0

        def _walk(node: Any) -> Any:
            nonlocal total
            if isinstance(node, str):
                res = self.redact_text(node)
                total += res.redaction_count
                return res.value
            if isinstance(node, list):
                return [_walk(item) for item in node]
            if isinstance(node, tuple):
                return tuple(_walk(item) for item in node)
            if isinstance(node, dict):
                is_domain_record = bool(_SAFE_NAME_CONTEXT_KEYS.intersection(node.keys()))
                cleaned: dict[str, Any] = {}
                for key, val in node.items():
                    lower_key = str(key).lower()
                    if (
                        lower_key in _SENSITIVE_DICT_KEYS
                        and not (lower_key == "name" and is_domain_record)
                        and val not in (None, "")
                    ):
                        cleaned[key] = _SENSITIVE_DICT_KEYS[lower_key]
                        total += 1
                    else:
                        cleaned[key] = _walk(val)
                return cleaned
            return copy.deepcopy(node)

        backend_used = "cloud_dlp+regex" if self._dlp_client is not None else "regex"
        return RedactionResult(value=_walk(payload), redaction_count=total, backend_used=backend_used)


_DEFAULT_REDACTOR = PIIRedactor(backend="regex")


def configure_redactor(*, backend: str = "regex", project_id: str | None = None) -> PIIRedactor:
    """Configure and return the module-level PII redactor."""
    global _DEFAULT_REDACTOR
    _DEFAULT_REDACTOR = PIIRedactor(backend=backend, project_id=project_id)
    return _DEFAULT_REDACTOR


def get_redactor() -> PIIRedactor:
    """Return the active module-level PII redactor."""
    return _DEFAULT_REDACTOR


def redact_text(text: str) -> str:
    """Convenience helper returning scrubbed text."""
    return _DEFAULT_REDACTOR.redact_text(text).value


def redact_structure(payload: Any) -> Any:
    """Convenience helper returning a scrubbed copy of a nested payload."""
    return _DEFAULT_REDACTOR.redact_structure(payload).value
