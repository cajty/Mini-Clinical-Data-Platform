"""Shared k-anonymity + fail-closed audit gate for query API services."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from app.core.errors import PrivacyRefusalError
from app.privacy.audit import record_query_audit
from app.privacy.k_anonymity import enforce_min_group


def guard_counts(
    db_path: Path,
    action: str,
    counts: Sequence[int],
    min_group_size: int,
    details: Mapping[str, object],
) -> None:
    """Refuse/audit small cells, or audit allowed; raises before results are returned."""
    try:
        enforce_min_group(counts, min_group_size)
    except PrivacyRefusalError:
        record_query_audit(
            db_path,
            action,
            "denied",
            cause="k_anonymity",
            details=details,
        )
        raise
    record_query_audit(
        db_path,
        action,
        "allowed",
        cause=None,
        details=details,
    )


def audit_rate_limited(
    db_path: Path,
    action: str,
    endpoint: str,
    min_group_size: int,
) -> None:
    """Audit a client-budget refusal without storing client address or request values."""
    record_query_audit(
        db_path,
        action,
        "denied",
        cause="rate_limited",
        details={"endpoint": endpoint, "min_group_size": min_group_size},
    )
