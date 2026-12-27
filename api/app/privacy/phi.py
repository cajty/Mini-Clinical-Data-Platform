"""Stored-column allowlists, PHI stripping, and forbidden-column scanning."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.core.errors import ValidationError
from app.privacy.pseudonym import encounter_pseudo, patient_pseudo

# Only these source columns may cross the privacy boundary into normalized rows.
# Optional fields REASONCODE/REASONDESCRIPTION and TYPE are allowed by the blank
# policy but intentionally not persisted, so they are not in these allowlists.
_ALLOWED_COLUMNS: dict[str, tuple[str, ...]] = {
    "patients.csv": ("Id", "BIRTHDATE", "DEATHDATE", "GENDER", "RACE", "ETHNICITY"),
    "conditions.csv": ("START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"),
    "medications.csv": ("START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"),
    "observations.csv": (
        "DATE",
        "PATIENT",
        "ENCOUNTER",
        "CODE",
        "DESCRIPTION",
        "VALUE",
        "UNITS",
    ),
}

_ID_HANDLERS = {
    "Id": (patient_pseudo, "patient_pseudo"),
    "PATIENT": (patient_pseudo, "patient_pseudo"),
    "ENCOUNTER": (encounter_pseudo, "encounter_pseudo"),
}

# Column names that must never exist in a persisted schema or API payload.
FORBIDDEN_IDENTIFIER_COLUMNS = frozenset(
    {
        "first",
        "last",
        "first_name",
        "last_name",
        "full_name",
        "name",
        "patient_name",
        "patient",
        "encounter",
        "ssn",
        "social_security_number",
        "driver",
        "drivers",
        "driver_license",
        "drivers_license",
        "passport",
        "prefix",
        "suffix",
        "maiden",
        "maiden_name",
        "birthplace",
        "address",
        "city",
        "state",
        "county",
        "zip",
        "zipcode",
        "zip_code",
        "postal_code",
        "lat",
        "lon",
        "latitude",
        "longitude",
        "patient_id",
        "subject_id",
        "encounter_id",
        "mrn",
        "nhs_number",
        "dob",
        "date_of_birth",
        "email",
        "phone",
        "marital",
        "payer",
        "payer_id",
        "healthcare_expenses",
        "healthcare_coverage",
    }
)


def _allowed_columns(source_file: str) -> tuple[str, ...]:
    columns = _ALLOWED_COLUMNS.get(source_file)
    if columns is None:
        raise ValidationError("unknown source file")
    return columns


def allowed_columns(source_file: str) -> frozenset[str]:
    """Return the stored-column allowlist for a known source CSV filename."""
    return frozenset(_allowed_columns(source_file))


def strip_phi(
    source_file: str,
    row: Mapping[str, str],
    hmac_key: str,
) -> dict[str, str | None]:
    """Keep allowlisted columns, map raw IDs to pseudonyms, and drop everything else."""
    columns = _allowed_columns(source_file)
    safe: dict[str, str | None] = {}
    for column in columns:
        if column not in row:
            continue
        raw = row.get(column) or ""
        handler = _ID_HANDLERS.get(column)
        if handler is None:
            safe[column] = raw
            continue
        pseudo_fn, target = handler
        safe[target] = pseudo_fn(hmac_key, raw)
    return safe


def scan_for_phi(columns: Sequence[str]) -> list[str]:
    """Return offending identifier column names in input order; empty when safe."""
    offending: list[str] = []
    for column in columns:
        lowered = column.strip().lower()
        is_raw_id = lowered == "id" and column != "id"
        if is_raw_id or lowered in FORBIDDEN_IDENTIFIER_COLUMNS:
            offending.append(column)
    return offending
