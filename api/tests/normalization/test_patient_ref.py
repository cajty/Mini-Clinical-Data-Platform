"""Known-patient reference check."""

from __future__ import annotations

from app.normalization import patient_ref


def test_known_patient_lookup() -> None:
    known = {"PAT-ONE", "PAT-TWO"}
    assert patient_ref.is_known_patient("PAT-ONE", known) is True
    assert patient_ref.is_known_patient("PAT-THREE", known) is False
    assert patient_ref.is_known_patient("", known) is False
    assert known == {"PAT-ONE", "PAT-TWO"}
