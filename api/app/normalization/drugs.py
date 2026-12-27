"""Pure drug-name normalization and metformin token detection."""

from __future__ import annotations

import re

_METFORMIN_TOKEN_RE = re.compile(r"(?<![a-z0-9])metformin(?![a-z0-9])")


def normalize_drug_name(value: str) -> str:
    """Trim, lowercase, and collapse all whitespace runs to single spaces."""
    return " ".join(value.lower().split())


def is_metformin(drug_name: str) -> bool:
    """Detect the standalone token ``metformin`` in a (raw or normalized) drug name."""
    normalized = normalize_drug_name(drug_name)
    return bool(_METFORMIN_TOKEN_RE.search(normalized))
