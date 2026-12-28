"""Structured aggregate query builder: model supplies an object, backend writes SQL."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agent.query_skill.common import AGE_BAND_SQL

FilterScalar = str | int | float | bool


class QueryFilter(BaseModel):
    """One whitelisted filter predicate; all filters are ANDed."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(min_length=1, max_length=32)
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in"] = "eq"
    value: FilterScalar | list[FilterScalar]


class QueryAggregateSpec(BaseModel):
    """Structured request for one aggregate query over the clinical tables."""

    model_config = ConfigDict(extra="forbid")

    base: Literal["patients", "conditions", "medications", "observations"] = "patients"
    metric: Literal["patient_count", "row_count", "avg", "sum"] = "patient_count"
    value_column: str | None = Field(default=None, max_length=32)
    group_by: list[str] = Field(default_factory=list, max_length=3)
    filters: list[QueryFilter] = Field(default_factory=list, max_length=8)
    date_bucket: Literal["none", "year", "quarter", "month"] = "none"
    limit: int = Field(default=100, ge=1, le=200)


class QuerySpecError(ValueError):
    """Invalid structured query specification; message is safe for the model."""


@dataclass(frozen=True)
class _Field:
    sql: str
    kind: str  # text | number | bool | date


_BASE_ALIASES = {
    "patients": "p",
    "conditions": "c",
    "medications": "m",
    "observations": "o",
}

_PATIENT_FIELDS = {
    "gender": _Field("p.gender", "text"),
    "race": _Field("p.race", "text"),
    "ethnicity": _Field("p.ethnicity", "text"),
    "birth_date": _Field("p.birth_date", "date"),
}

_TABLE_FIELDS = {
    "patients": {},
    "conditions": {
        "condition_code": _Field("c.code", "text"),
        "condition_description": _Field("c.description", "text"),
        "start_date": _Field("c.start_date", "date"),
        "stop_date": _Field("c.stop_date", "date"),
    },
    "medications": {
        "drug_name": _Field("m.drug_name", "text"),
        "rxnorm_code": _Field("m.rxnorm_code", "text"),
        "is_metformin": _Field("m.is_metformin", "bool"),
        "start_date": _Field("m.start_date", "date"),
        "stop_date": _Field("m.stop_date", "date"),
    },
    "observations": {
        "loinc_code": _Field("o.loinc_code", "text"),
        "observation_description": _Field("o.description", "text"),
        "unit": _Field("o.unit", "text"),
        "value_num": _Field("o.value_num", "number"),
        "value_text": _Field("o.value_text", "text"),
        "obs_date": _Field("o.obs_date", "date"),
    },
}

_PATIENT_DIMENSIONS = {
    "gender": ("p.gender", "gender"),
    "race": ("p.race", "race"),
    "ethnicity": ("p.ethnicity", "ethnicity"),
    "age_band": (AGE_BAND_SQL, "age_band"),
}

_TABLE_DIMENSIONS = {
    "patients": {},
    "conditions": {
        "condition_code": ("c.code", "condition_code"),
        "condition_description": ("c.description", "condition_description"),
    },
    "medications": {
        "drug_name": ("m.drug_name", "drug_name"),
        "rxnorm_code": ("m.rxnorm_code", "rxnorm_code"),
        "is_metformin": ("m.is_metformin", "is_metformin"),
    },
    "observations": {
        "loinc_code": ("o.loinc_code", "loinc_code"),
        "observation_description": ("o.description", "observation_description"),
        "unit": ("o.unit", "unit"),
        "value_text": ("o.value_text", "value_text"),
    },
}

_VALUE_COLUMNS = {
    "patients": {},
    "conditions": {},
    "medications": {"is_metformin": "m.is_metformin"},
    "observations": {"value_num": "o.value_num"},
}

_DATE_COLUMNS = {
    "conditions": "c.start_date",
    "medications": "m.start_date",
    "observations": "o.obs_date",
}

_OP_SQL = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
_COMPARISON_KINDS = frozenset({"number", "date"})


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _number_literal(value: float) -> str:
    return str(int(value)) if value.is_integer() else repr(value)


def _text_literal(value: object) -> str:
    if not isinstance(value, str):
        raise QuerySpecError("text filter value must be a string")
    text = value.strip()
    if not text or len(text) > 120 or any(ord(char) < 32 for char in text):
        raise QuerySpecError("text filter value must be 1-120 printable characters")
    return _quote(text)


def _number_value(label: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise QuerySpecError(f"{label} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise QuerySpecError(f"{label} must be a finite number")
    return number


def _literal(kind: str, value: object) -> str:
    if kind == "text":
        return _text_literal(value)
    if kind == "bool":
        if not isinstance(value, bool):
            raise QuerySpecError("boolean filter value must be true or false")
        return "TRUE" if value else "FALSE"
    if kind == "number":
        return _number_literal(_number_value("numeric filter value", value))
    if not isinstance(value, str) or len(value) != 10:
        raise QuerySpecError("date filter value must be YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise QuerySpecError("date filter value must be YYYY-MM-DD") from exc
    return _quote(parsed.isoformat())


def _in_values(kind: str, value: object) -> list[str]:
    if kind in {"bool", "date"}:
        raise QuerySpecError("IN is only supported for text and numeric fields")
    if not isinstance(value, list) or not 1 <= len(value) <= 20:
        raise QuerySpecError("IN filter value must be a list of 1-20 values")
    return [_literal(kind, item) for item in value]


def _filter_sql(query_filter: QueryFilter, fields: dict[str, _Field]) -> str:
    field = fields.get(query_filter.field.strip().lower())
    if field is None:
        raise QuerySpecError(f"unknown or disallowed filter field: {query_filter.field}")
    if query_filter.op == "in":
        values = _in_values(field.kind, query_filter.value)
        return f"{field.sql} IN (" + ", ".join(values) + ")"
    if query_filter.op not in {"eq", "ne"} and field.kind not in _COMPARISON_KINDS:
        raise QuerySpecError(f"operator {query_filter.op} requires a numeric or date field")
    if isinstance(query_filter.value, list):
        raise QuerySpecError(f"operator {query_filter.op} takes one scalar value")
    return f"{field.sql} {_OP_SQL[query_filter.op]} {_literal(field.kind, query_filter.value)}"


def _from_sql(base: str) -> str:
    if base == "patients":
        return "FROM patients p"
    alias = _BASE_ALIASES[base]
    return f"FROM {base} {alias} JOIN patients p ON p.patient_pseudo = {alias}.patient_pseudo"


def _group_parts(spec: QueryAggregateSpec) -> list[tuple[str, str]]:
    parts: list[tuple[str, str]] = []
    if spec.date_bucket != "none":
        date_column = _DATE_COLUMNS.get(spec.base)
        if date_column is None:
            raise QuerySpecError("date_bucket is not supported for the patients base")
        parts.append((f"date_trunc('{spec.date_bucket}', {date_column})", "period"))
    if len(spec.group_by) > 3 or len({item.strip().lower() for item in spec.group_by}) != len(spec.group_by):
        raise QuerySpecError("group_by accepts up to 3 unique dimensions")
    dimensions = {**_PATIENT_DIMENSIONS, **_TABLE_DIMENSIONS[spec.base]}
    for raw in spec.group_by:
        name = raw.strip().lower()
        dimension = dimensions.get(name)
        if dimension is None:
            raise QuerySpecError(f"unknown or disallowed group_by dimension: {raw}")
        parts.append(dimension)
    return parts


def _metric_parts(spec: QueryAggregateSpec) -> list[str]:
    if spec.metric in {"patient_count", "row_count"}:
        if spec.value_column is not None:
            raise QuerySpecError(f"{spec.metric} does not take value_column")
        if spec.metric == "patient_count":
            return ["COUNT(DISTINCT p.patient_pseudo) AS patient_count"]
        return ["COUNT(*) AS row_count", "COUNT(DISTINCT p.patient_pseudo) AS patient_count"]
    column = (spec.value_column or "").strip().lower()
    value_sql = _VALUE_COLUMNS[spec.base].get(column)
    if value_sql is None:
        raise QuerySpecError(f"{spec.metric} requires a numeric value_column for {spec.base}")
    function = "SUM" if spec.metric == "sum" else "AVG"
    return [
        f"{function}({value_sql}) AS metric_value",
        "COUNT(DISTINCT p.patient_pseudo) AS patient_count",
    ]


def compile_aggregate(spec: QueryAggregateSpec) -> str:
    """Compile a structured spec to guarded aggregate SQL."""
    if spec.base not in _BASE_ALIASES:
        raise QuerySpecError("unsupported base table")
    fields = {**_PATIENT_FIELDS, **_TABLE_FIELDS[spec.base]}
    filters = [_filter_sql(item, fields) for item in spec.filters]
    groups = _group_parts(spec)
    select_parts = [f"{expr} AS {alias}" for expr, alias in groups] + _metric_parts(spec)
    sql = "SELECT " + ", ".join(select_parts) + " " + _from_sql(spec.base)
    if filters:
        sql += " WHERE " + " AND ".join(filters)
    if groups:
        positions = ", ".join(str(index) for index in range(1, len(groups) + 1))
        sql += f" GROUP BY {positions} ORDER BY patient_count DESC"
    return f"{sql} LIMIT {spec.limit}"


def aggregate_guide() -> dict[str, object]:
    """JSON-safe summary of the structured query capabilities."""
    return {
        "base_tables": {
            base: {
                "group_by": sorted(_TABLE_DIMENSIONS[base]),
                "filter_fields": {key: value.kind for key, value in _TABLE_FIELDS[base].items()},
                "numeric_value_columns": sorted(_VALUE_COLUMNS[base]),
                "date_bucket": base in _DATE_COLUMNS,
            }
            for base in _BASE_ALIASES
        },
        "patient_group_by": sorted(_PATIENT_DIMENSIONS),
        "patient_filter_fields": {key: value.kind for key, value in _PATIENT_FIELDS.items()},
        "metrics": ["patient_count", "row_count", "avg", "sum"],
        "operators": ["eq", "ne", "gt", "gte", "lt", "lte", "in"],
        "date_buckets": ["none", "year", "quarter", "month"],
        "notes": [
            "Filters are ANDed. For OR, expressions, joins, or custom cohorts use raw SQL fallback.",
            "Results always include patient_count and pass k-anonymity/audit.",
        ],
    }
