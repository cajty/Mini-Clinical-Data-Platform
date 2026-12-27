"""Stable HMAC pseudonyms for patients and encounters."""

from __future__ import annotations

import re

import pytest

from app.privacy import pseudonym

KEY = "test-only-key"


def test_patient_pseudo_is_stable_readable_and_raw_free() -> None:
    first = pseudonym.patient_pseudo(KEY, "RAW-PATIENT-0001")
    second = pseudonym.patient_pseudo(KEY, "  RAW-PATIENT-0001  ")

    assert first == second
    assert first.startswith("PAT-")
    assert len(first) == len("PAT-") + pseudonym.TOKEN_LENGTH == 16
    assert re.fullmatch(r"PAT-[0-9A-F]{12}", first)
    assert "RAW-PATIENT-0001" not in first


def test_encounter_pseudo_prefix_and_blank_handling() -> None:
    encounter = pseudonym.encounter_pseudo(KEY, "RAW-ENCOUNTER-0001")

    assert encounter is not None
    assert re.fullmatch(r"ENC-[0-9A-F]{12}", encounter)
    assert "RAW-ENCOUNTER-0001" not in encounter
    assert pseudonym.encounter_pseudo(KEY, "") is None
    assert pseudonym.encounter_pseudo(KEY, "   ") is None
    assert pseudonym.encounter_pseudo(KEY, None) is None


def test_key_and_domain_separation() -> None:
    same_value = "RAW-ID-123"
    assert pseudonym.patient_pseudo("key-a", same_value) != pseudonym.patient_pseudo(
        "key-b", same_value
    )
    assert pseudonym.encounter_pseudo("key-a", same_value) != pseudonym.encounter_pseudo(
        "key-b", same_value
    )
    assert pseudonym.patient_pseudo(KEY, same_value) != pseudonym.encounter_pseudo(
        KEY, same_value
    )


def test_empty_key_and_empty_patient_id_refused() -> None:
    with pytest.raises(ValueError):
        pseudonym.patient_pseudo("", "RAW-ID-123")
    with pytest.raises(ValueError):
        pseudonym.encounter_pseudo("", "RAW-ENCOUNTER-123")
    with pytest.raises(ValueError):
        pseudonym.encounter_pseudo("", "")
    with pytest.raises(ValueError):
        pseudonym.patient_pseudo(KEY, "")
    with pytest.raises(ValueError):
        pseudonym.patient_pseudo(KEY, "   ")
    with pytest.raises(ValueError):
        pseudonym.patient_pseudo(KEY, None)  # type: ignore[arg-type]
