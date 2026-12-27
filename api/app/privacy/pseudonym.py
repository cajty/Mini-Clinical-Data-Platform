"""Stable HMAC-SHA256 fake IDs; raw identifiers never stored or logged.

No memoization cache: caching by raw identifier would retain PHI in process memory.
"""

from __future__ import annotations

import hashlib
import hmac

PREFIX_PATIENT = "PAT"
PREFIX_ENCOUNTER = "ENC"
TOKEN_LENGTH = 12


def _require_key(hmac_key: str) -> None:
    if not hmac_key:
        raise ValueError("hmac_key required")


def _fake_id(hmac_key: str, prefix: str, raw_value: str) -> str:
    _require_key(hmac_key)
    value = raw_value.strip()
    if not value:
        raise ValueError("value required")
    # Domain-separate patient and encounter tokens, then truncate hex for readability.
    message = f"{prefix}:{value}".encode("utf-8")
    token = hmac.new(hmac_key.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"{prefix}-{token[:TOKEN_LENGTH].upper()}"


def patient_pseudo(hmac_key: str, raw_id: str) -> str:
    """Return a stable readable pseudonym such as ``PAT-1A2B3C4D5E6F``."""
    return _fake_id(hmac_key, PREFIX_PATIENT, "" if raw_id is None else str(raw_id))


def encounter_pseudo(hmac_key: str, raw_encounter_id: str | None) -> str | None:
    """Return a stable ``ENC-...`` pseudonym, or None for a blank encounter."""
    _require_key(hmac_key)
    raw = "" if raw_encounter_id is None else str(raw_encounter_id).strip()
    if not raw:
        return None
    return _fake_id(hmac_key, PREFIX_ENCOUNTER, raw)
