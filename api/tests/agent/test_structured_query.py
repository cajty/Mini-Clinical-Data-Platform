"""Structured query_aggregate spec compiles safely and executes with k-checks."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.query_skill import (
    QueryAggregateSpec,
    QueryFilter,
    QuerySpecError,
    compile_aggregate,
)
from app.agent.sql_guard import validate_sql
from app.agent.sql_runner import run_sql_query

VALID_SPECS = (
    {"base": "patients", "group_by": ["gender"]},
    {"base": "patients", "group_by": ["age_band"]},
    {
        "base": "conditions",
        "filters": [{"field": "condition_code", "op": "eq", "value": "44054006"}],
        "group_by": ["gender"],
    },
    {
        "base": "conditions",
        "filters": [{"field": "condition_code", "op": "in", "value": ["A", "B"]}],
        "group_by": ["condition_code"],
        "metric": "row_count",
    },
    {
        "base": "medications",
        "filters": [{"field": "is_metformin", "op": "eq", "value": True}],
        "metric": "sum",
        "value_column": "is_metformin",
    },
    {
        "base": "observations",
        "filters": [
            {"field": "loinc_code", "op": "eq", "value": "4548-4"},
            {"field": "unit", "op": "eq", "value": "%"},
            {"field": "value_num", "op": "gte", "value": 5.7},
        ],
        "metric": "avg",
        "value_column": "value_num",
        "group_by": ["gender"],
        "date_bucket": "month",
    },
    {
        "base": "patients",
        "filters": [
            {"field": "birth_date", "op": "gte", "value": "1980-01-01"},
            {"field": "gender", "op": "in", "value": ["F", "M"]},
        ],
    },
    {
        "base": "observations",
        "filters": [
            {"field": "observation_description", "op": "eq", "value": "x' OR 1=1"}
        ],
        "group_by": ["loinc_code"],
    },
)


@pytest.mark.parametrize("spec_data", VALID_SPECS)
def test_valid_specs_compile_through_guard(spec_data: dict[str, object]) -> None:
    sql = compile_aggregate(QueryAggregateSpec(**spec_data))  # type: ignore[arg-type]
    assert "COUNT(DISTINCT p.patient_pseudo) AS patient_count" in sql
    assert validate_sql(sql)


INVALID_SPECS = (
    {"base": "patients", "group_by": ["drug_name"]},
    {"base": "patients", "metric": "avg", "value_column": "value_num"},
    {"base": "conditions", "metric": "avg", "value_column": "value_num"},
    {"base": "patients", "filters": [{"field": "patient_pseudo", "value": "x"}]},
    {"base": "observations", "filters": [{"field": "loinc_code", "op": "gt", "value": "x"}]},
    {"base": "observations", "filters": [{"field": "obs_date", "op": "eq", "value": "bad"}]},
    {"base": "observations", "filters": [{"field": "loinc_code", "op": "in", "value": []}]},
    {"base": "patients", "date_bucket": "month"},
    {"base": "patients", "group_by": ["gender", "gender"]},
)


@pytest.mark.parametrize("spec_data", INVALID_SPECS)
def test_invalid_specs_rejected(spec_data: dict[str, object]) -> None:
    with pytest.raises(QuerySpecError):
        compile_aggregate(QueryAggregateSpec(**spec_data))  # type: ignore[arg-type]


def test_model_validation_rejects_unknown_fields_and_ops() -> None:
    with pytest.raises(ValueError):
        QueryAggregateSpec(base="audit")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        QueryFilter(field="gender", op="drop", value="x")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        QueryAggregateSpec(limit=201)


def test_structured_queries_execute_on_agent_db(agent_db: Path) -> None:
    gender = compile_aggregate(QueryAggregateSpec(base="patients", group_by=["gender"]))
    assert run_sql_query(agent_db, gender, 3).rows == [
        {"gender": "F", "patient_count": 3},
        {"gender": "M", "patient_count": 3},
    ]

    codes = compile_aggregate(
        QueryAggregateSpec(
            base="conditions",
            filters=[QueryFilter(field="condition_code", op="in", value=["A", "B"])],
            group_by=["gender"],
        )
    )
    assert run_sql_query(agent_db, codes, 3).rows == [
        {"gender": "F", "patient_count": 3},
        {"gender": "M", "patient_count": 3},
    ]

    avg = compile_aggregate(
        QueryAggregateSpec(
            base="observations",
            metric="avg",
            value_column="value_num",
            group_by=["gender"],
            filters=[
                QueryFilter(field="loinc_code", value="4548-4"),
                QueryFilter(field="unit", value="%"),
                QueryFilter(field="value_num", op="gte", value=5.7),
            ],
        )
    )
    rows = {row["gender"]: row for row in run_sql_query(agent_db, avg, 3).rows}
    assert rows["F"] == {"gender": "F", "metric_value": 6.0, "patient_count": 3}
    assert rows["M"] == {"gender": "M", "metric_value": 7.0, "patient_count": 3}

    row_count = compile_aggregate(
        QueryAggregateSpec(
            base="conditions",
            metric="row_count",
            filters=[QueryFilter(field="condition_code", value="A")],
        )
    )
    assert run_sql_query(agent_db, row_count, 3).rows == [
        {"row_count": 4, "patient_count": 4}
    ]

    month = compile_aggregate(
        QueryAggregateSpec(
            base="observations",
            filters=[QueryFilter(field="loinc_code", value="4548-4")],
            group_by=["gender"],
            date_bucket="month",
        )
    )
    rows = run_sql_query(agent_db, month, 3).rows
    assert {row["period"] for row in rows} == {"2024-02-01T00:00:00"}
    assert {row["gender"] for row in rows} == {"F", "M"}
