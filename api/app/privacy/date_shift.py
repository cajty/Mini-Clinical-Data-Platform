"""Deterministic, bounded per-patient date-shift offsets derived from pseudonyms."""

from __future__ import annotations

import hashlib

DEFAULT_MAX_SHIFT_DAYS = 1825


def _require_pseudonym(patient_pseudo: str) -> str:
    if not isinstance(patient_pseudo, str) or not patient_pseudo.strip():
        raise ValueError("patient_pseudo required")
    return patient_pseudo.strip()


def _require_max_shift(max_shift_days: int) -> int:
    if (
        isinstance(max_shift_days, bool)
        or not isinstance(max_shift_days, int)
        or max_shift_days < 0
    ):
        raise ValueError("max_shift_days must be a non-negative integer")
    return max_shift_days


def date_offset(patient_pseudo: str, max_shift_days: int = DEFAULT_MAX_SHIFT_DAYS) -> int:
    """Return a stable offset in [-max_shift_days, +max_shift_days] from a pseudonym."""
    pseudo = _require_pseudonym(patient_pseudo)
    limit = _require_max_shift(max_shift_days)
    digest = hashlib.sha256(f"shift:{pseudo}".encode("utf-8")).digest()
    span = 2 * limit + 1
    return (int.from_bytes(digest[:8], "big") % span) - limit
