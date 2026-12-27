"""Whitelisted aggregate query validation, SQL building, and privacy-guarded run."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.core.errors import ValidationError
from app.core.timeutil import parse_iso_date
from app.privacy.audit import record_query_audit
from app.query_api.guard import guard_counts
from app.query_api.repo import fetch_aggregate

ENDPOINT = "/api/v1/queries/aggregate"
ACTION = "aggregate_query"

_CODE_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
_UNIT_RE = re.compile(r"^\S{1,32}$")


@dataclass(frozen=True)
class _FilterSpec:
    key: str
    column: str
    operator: str


@dataclass(frozen=True)
class _Dimension:
    table: str
    key_column: str
    label_column: str
    filters: tuple[_FilterSpec, ...]


_DIMENSIONS: dict[str, _Dimension] = {
    "diagnosis": _Dimension(
        table="conditions",
        key_column="code",
        label_column="description",
        filters=(
            _FilterSpec("code", "code", "="),
            _FilterSpec("date_from", "start_date", ">="),
            _FilterSpec("date_to", "start_date", "<="),
        ),
    ),
    "drug": _Dimension(
        table="medications",
        key_column="drug_name",
        label_column="drug_name",
        filters=(
            _FilterSpec("rxnorm_code", "rxnorm_code", "="),
            _FilterSpec("metformin_only", "is_metformin", "="),
            _FilterSpec("date_from", "start_date", ">="),
            _FilterSpec("date_to", "start_date", "<="),
        ),
    ),
    "lab": _Dimension(
        table="observations",
        key_column="loinc_code",
        label_column="description",
        filters=(
            _FilterSpec("loinc_code", "loinc_code", "="),
            _FilterSpec("unit", "unit", "="),
            _FilterSpec("min_value", "value_num", ">="),
            _FilterSpec("max_value", "value_num", "<="),
            _FilterSpec("date_from", "obs_date", ">="),
            _FilterSpec("date_to", "obs_date", "<="),
        ),
    ),
}


def _dimension(group_by: str) -> _Dimension:
    dimension = _DIMENSIONS.get(group_by)
    if dimension is None:
        raise ValidationError("unsupported group_by")
    return dimension


def validate_group_by(group_by: object) -> str:
    """Validate group_by against the static dimension whitelist."""
    if not isinstance(group_by, str):
        raise ValidationError("unsupported group_by")
    _dimension(group_by)
    return group_by


def _validate_code(value: object) -> str:
    if not isinstance(value, str):
        raise ValidationError("invalid filter value")
    text = value.strip()
    if _CODE_RE.fullmatch(text) is None:
        raise ValidationError("invalid filter value")
    return text


def _validate_unit(value: object) -> str:
    if not isinstance(value, str):
        raise ValidationError("invalid filter value")
    text = value.strip()
    if _UNIT_RE.fullmatch(text) is None:
        raise ValidationError("invalid filter value")
    return text


def _validate_bool(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValidationError("invalid filter value")
    return value


def _validate_date(value: object) -> date:
    if not isinstance(value, str):
        raise ValidationError("invalid filter date")
    try:
        return parse_iso_date(value)
    except ValueError as exc:
        raise ValidationError("invalid filter date") from exc


def _validate_number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValidationError("invalid numeric filter")
    try:
        number = float(value)
    except ValueError as exc:
        raise ValidationError("invalid numeric filter") from exc
    if not math.isfinite(number):
        raise ValidationError("invalid numeric filter")
    return number


_FILTER_VALIDATORS: dict[str, Callable[[object], object]] = {
    "code": _validate_code,
    "rxnorm_code": _validate_code,
    "loinc_code": _validate_code,
    "unit": _validate_unit,
    "metformin_only": _validate_bool,
    "date_from": _validate_date,
    "date_to": _validate_date,
    "min_value": _validate_number,
    "max_value": _validate_number,
}


def _ensure_allowed_keys(
    dimension: _Dimension, filters: Mapping[str, object]
) -> None:
    allowed = {spec.key for spec in dimension.filters}
    if any(not isinstance(key, str) or key not in allowed for key in filters):
        raise ValidationError("unsupported filter key")


def _validate_date_range(values: Mapping[str, object]) -> None:
    start = values.get("date_from")
    end = values.get("date_to")
    if isinstance(start, date) and isinstance(end, date) and start > end:
        raise ValidationError("date_from must not be after date_to")


def _validate_numeric_range(values: Mapping[str, object]) -> None:
    low = values.get("min_value")
    high = values.get("max_value")
    if isinstance(low, float) and isinstance(high, float) and low > high:
        raise ValidationError("min_value must not exceed max_value")


def validate_filters(
    group_by: str, filters: Mapping[str, object]
) -> dict[str, object]:
    """Validate whitelisted filter keys/values for the selected dimension."""
    dimension = _dimension(group_by)
    if not isinstance(filters, Mapping):
        raise ValidationError("filters must be an object")
    _ensure_allowed_keys(dimension, filters)
    validated = {
        key: _FILTER_VALIDATORS[key](value) for key, value in filters.items()
    }
    _validate_date_range(validated)
    _validate_numeric_range(validated)
    return validated


def build_aggregate_sql(
    group_by: str,
    filters: Mapping[str, object],
) -> tuple[str, list[object]]:
    """Build parameterized aggregate SQL from static whitelist fragments only."""
    dimension = _dimension(group_by)
    _ensure_allowed_keys(dimension, filters)
    clauses: list[str] = []
    params: list[object] = []
    for spec in dimension.filters:
        if spec.key in filters:
            clauses.append(f"{spec.column} {spec.operator} ?")
            params.append(filters[spec.key])
    parts = [
        f'SELECT {dimension.key_column} AS "key", '
        f'MIN({dimension.label_column}) AS "label", '
        'COUNT(DISTINCT patient_pseudo) AS "patient_count"',
        f"FROM {dimension.table}",
    ]
    if clauses:
        parts.append("WHERE " + " AND ".join(clauses))
    parts.append(f"GROUP BY {dimension.key_column}")
    parts.append('ORDER BY "patient_count" DESC, "key" ASC')
    return " ".join(parts), params


def _base_details(min_group_size: int) -> dict[str, object]:
    return {"endpoint": ENDPOINT, "min_group_size": min_group_size}


def _decision_details(
    group_by: str,
    filters: Mapping[str, object],
    min_group_size: int,
) -> dict[str, object]:
    details = _base_details(min_group_size)
    details["group_by"] = group_by
    details["filter_keys"] = sorted(str(key) for key in filters)
    return details


def _prepare_query(
    db_path: Path,
    group_by: str,
    filters: Mapping[str, object],
    min_group_size: int,
) -> tuple[str, dict[str, object]]:
    try:
        checked_group_by = validate_group_by(group_by)
        checked_filters = validate_filters(checked_group_by, filters)
    except ValidationError:
        record_query_audit(
            db_path,
            ACTION,
            "denied",
            cause="validation",
            details=_base_details(min_group_size),
        )
        raise
    return checked_group_by, checked_filters


def _normalize_rows(rows: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    return [
        {
            "key": str(row["key"]),
            "label": str(row["label"]),
            "patient_count": int(row["patient_count"]),  # type: ignore[arg-type]
        }
        for row in rows
    ]


def run_aggregate(
    db_path: Path,
    group_by: str,
    filters: Mapping[str, object],
    min_group_size: int,
) -> list[dict[str, object]]:
    """Run a whitelisted aggregate with k-anonymity enforcement and audit."""
    checked_group_by, checked_filters = _prepare_query(
        db_path, group_by, filters, min_group_size
    )
    details = _decision_details(checked_group_by, checked_filters, min_group_size)
    sql, params = build_aggregate_sql(checked_group_by, checked_filters)
    rows = _normalize_rows(fetch_aggregate(db_path, sql, params))
    counts = [int(row["patient_count"]) for row in rows]  # type: ignore[arg-type]
    guard_counts(db_path, ACTION, counts, min_group_size, details)
    return rows
