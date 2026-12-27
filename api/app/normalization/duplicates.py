"""Pure exact-duplicate fingerprinting over canonical normalized rows."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import date, datetime


def _json_default(value: object) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError(f"unsupported fingerprint value type: {type(value).__name__}")


def row_fingerprint(row: Mapping[str, object]) -> str:
    """Stable SHA-256 hex digest of a row's canonical JSON representation."""
    payload = json.dumps(
        row,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
        allow_nan=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def is_duplicate(seen: set[str], fingerprint: str) -> bool:
    """Record ``fingerprint`` and return True when it was already seen."""
    if fingerprint in seen:
        return True
    seen.add(fingerprint)
    return False
