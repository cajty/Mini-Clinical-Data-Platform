"""Hashed, non-reversible row reference for the ingest issue ledger."""

from __future__ import annotations

import hashlib
import json


def row_reference(source_file: str, row_number: int) -> str:
    """Return a deterministic SHA-256 reference for (file, row); never raw cell values."""
    payload = json.dumps([source_file, row_number], separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
