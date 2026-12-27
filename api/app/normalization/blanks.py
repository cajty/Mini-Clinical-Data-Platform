"""Pure blank-value and required-field rules."""

from __future__ import annotations

from collections.abc import Mapping, Sequence


def is_blank(value: str | None) -> bool:
    """Return True for missing, None, empty, or whitespace-only values."""
    return value is None or not str(value).strip()


def missing_required(row: Mapping[str, str], required: Sequence[str]) -> list[str]:
    """Return missing required field names in policy order (never cell values)."""
    return [field for field in required if is_blank(row.get(field))]
