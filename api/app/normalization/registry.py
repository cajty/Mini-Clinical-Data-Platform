"""Canonical rule codes, descriptions, apply order, and shared issue factory."""

from __future__ import annotations

from collections.abc import Mapping

RULE_MALFORMED_ROW = "malformed_row"
RULE_MISSING_REQUIRED = "missing_required"
RULE_INVALID_DATE = "invalid_date"
RULE_UNIT_MISMATCH = "unit_mismatch"
RULE_NON_NUMERIC_VALUE = "non_numeric_value"
RULE_UNKNOWN_PATIENT = "unknown_patient"
RULE_DUPLICATE_ROW = "duplicate_row"

# Apply order for one source row (duplicate check happens after normalization/privacy).
RULE_CODES: tuple[str, ...] = (
    RULE_MALFORMED_ROW,
    RULE_MISSING_REQUIRED,
    RULE_INVALID_DATE,
    RULE_UNIT_MISMATCH,
    RULE_NON_NUMERIC_VALUE,
    RULE_UNKNOWN_PATIENT,
    RULE_DUPLICATE_ROW,
)

RULE_DESCRIPTIONS: Mapping[str, str] = {
    RULE_MALFORMED_ROW: "row shape does not match the checked CSV header",
    RULE_MISSING_REQUIRED: "a required field is blank",
    RULE_INVALID_DATE: "a date is blank where required, impossible, or not ISO-8601",
    RULE_UNIT_MISMATCH: "a registered LOINC code has a missing or noncanonical unit",
    RULE_NON_NUMERIC_VALUE: "a registered lab value or HbA1c is not a finite number",
    RULE_UNKNOWN_PATIENT: "patient reference is not an accepted patient in this ingest",
    RULE_DUPLICATE_ROW: "canonical normalized row was already seen in this file",
}

_ACTIONS = frozenset({"rejected", "removed", "normalized"})


def rule_codes() -> tuple[str, ...]:
    """Return canonical rule codes in apply order."""
    return RULE_CODES


def rule_descriptions() -> dict[str, str]:
    """Return a copy of rule code -> safe static description."""
    return dict(RULE_DESCRIPTIONS)


def make_issue(
    source_file: str,
    row_number: int,
    rule: str,
    reason: str,
    action: str = "rejected",
) -> dict[str, object]:
    """Build one structured issue record; callers pass static reasons without raw values."""
    if rule not in RULE_DESCRIPTIONS:
        raise ValueError("unknown rule code")
    if action not in _ACTIONS:
        raise ValueError("unknown action")
    return {
        "source_file": source_file,
        "row_number": row_number,
        "rule": rule,
        "reason": reason,
        "action": action,
    }
