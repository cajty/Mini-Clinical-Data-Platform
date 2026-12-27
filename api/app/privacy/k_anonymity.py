"""Minimum group size policy and refusal bodies for aggregate queries."""

from __future__ import annotations

from collections.abc import Sequence

from app.core.errors import PrivacyRefusalError

REFUSAL_ERROR = "privacy_refusal"
REFUSAL_REASON = "count below minimum group size"


def _require_threshold(min_group_size: int) -> None:
    if (
        isinstance(min_group_size, bool)
        or not isinstance(min_group_size, int)
        or min_group_size < 1
    ):
        raise ValueError("min_group_size must be a positive integer")


def is_count_allowed(count: int, min_group_size: int) -> bool:
    """True when a cell count meets the minimum group size."""
    _require_threshold(min_group_size)
    return count >= min_group_size


def enforce_min_group(counts: Sequence[int], min_group_size: int) -> None:
    """Refuse the whole query when any cell is below the minimum group size."""
    _require_threshold(min_group_size)
    if not all(is_count_allowed(count, min_group_size) for count in counts):
        raise PrivacyRefusalError(REFUSAL_REASON)


def refusal_body(min_group_size: int) -> dict[str, str]:
    """Return the exact refusal JSON body; never contains a count or threshold number."""
    _require_threshold(min_group_size)
    return {"error": REFUSAL_ERROR, "reason": REFUSAL_REASON}
