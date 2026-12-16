"""Tools for looking up synthetic resident tree-rebate applications with PII scrubbing."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from canopy_watershed_planner.data.loader import load_rebate_applications
from canopy_watershed_planner.models import (
    LookupRebateInput,
    RedactedRebateOutput,
    ToolErrorResponse,
)
from canopy_watershed_planner.observability.redaction import get_redactor


def lookup_resident_rebate_application(application_id: str) -> dict[str, Any]:
    """Look up a synthetic resident tree-planting rebate application with PII redacted.

    Personal identifiers (name, email, phone, street address, tax ID) are scrubbed
    via the active PII redactor before returning the response to the LLM or logs.

    Args:
        application_id: Synthetic rebate application ID (e.g., ``"REB-2026-0001"``).

    Returns:
        A dict matching ``RedactedRebateOutput`` with scrubbed contact fields, or
        ``ToolErrorResponse`` with valid synthetic application IDs if not found.
    """
    try:
        params = LookupRebateInput(application_id=application_id)
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_APPLICATION_ID",
            message=f"Invalid application_id: {exc.errors()[0]['msg']}",
            recovery_instructions="Provide a rebate application ID like 'REB-2026-0001'.",
        ).model_dump()

    apps = {a["application_id"].upper(): a for a in load_rebate_applications()}
    record = apps.get(params.application_id.upper())
    if record is None:
        return ToolErrorResponse(
            error_code="REBATE_APPLICATION_NOT_FOUND",
            message=f"Rebate application '{params.application_id}' was not found.",
            recovery_instructions=(
                "Verify the application ID with the user, or pick a synthetic demo "
                "ID from valid_options."
            ),
            valid_options=sorted(apps.keys()),
        ).model_dump()

    raw_contact = {
        "applicant_name": record["applicant_name"],
        "applicant_email": record["applicant_email"],
        "applicant_phone": record["applicant_phone"],
        "street_address": record["street_address"],
        "tax_id_last4": record["tax_id_last4"],
    }
    redaction_result = get_redactor().redact_structure(raw_contact)

    return RedactedRebateOutput(
        application_id=record["application_id"],
        district=record["district"],
        requested_species_id=record["requested_species_id"],
        quantity=int(record["quantity"]),
        requested_rebate_usd=float(record["requested_rebate_usd"]),
        application_status=record["status"],
        submitted_date=record["submitted_date"],
        applicant_contact_redacted=redaction_result.value,
        pii_fields_redacted_count=redaction_result.redaction_count,
    ).model_dump()
