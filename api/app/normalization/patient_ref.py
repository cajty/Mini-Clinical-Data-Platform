"""Pure known-patient reference check."""

from __future__ import annotations


def is_known_patient(patient_ref: str, known_patients: set[str]) -> bool:
    """Return True when the patient reference is in the accepted patient set."""
    return patient_ref in known_patients
