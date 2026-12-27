"""Canonical rule codes and issue factory."""

from __future__ import annotations

import pytest

from app.normalization import registry


def test_rule_codes_are_stable_and_ordered() -> None:
    assert registry.rule_codes() == (
        "malformed_row",
        "missing_required",
        "invalid_date",
        "unit_mismatch",
        "non_numeric_value",
        "unknown_patient",
        "duplicate_row",
    )
    assert registry.rule_codes() == registry.RULE_CODES


def test_rule_descriptions_cover_all_codes_and_return_copy() -> None:
    descriptions = registry.rule_descriptions()
    assert set(descriptions) == set(registry.rule_codes())
    assert all(text.strip() for text in descriptions.values())
    descriptions["missing_required"] = "mutated"
    assert registry.rule_descriptions()["missing_required"] != "mutated"


def test_make_issue_shape_and_defaults() -> None:
    issue = registry.make_issue("observations.csv", 7, "unit_mismatch", "unit does not match LOINC")
    assert issue == {
        "source_file": "observations.csv",
        "row_number": 7,
        "rule": "unit_mismatch",
        "reason": "unit does not match LOINC",
        "action": "rejected",
    }
    removed = registry.make_issue(
        "medications.csv", 2, "duplicate_row", "duplicate row", action="removed"
    )
    assert removed["action"] == "removed"


def test_make_issue_rejects_unknown_rule_or_action() -> None:
    with pytest.raises(ValueError):
        registry.make_issue("patients.csv", 1, "not_a_rule", "safe reason")
    with pytest.raises(ValueError):
        registry.make_issue("patients.csv", 1, "missing_required", "safe reason", action="ignored")
