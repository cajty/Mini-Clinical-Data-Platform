"""Whitelisted aggregate validation, SQL building, privacy refusal, and audit."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pytest

from app.core.db import connect_read_only
from app.core.errors import DatabaseUnavailableError, PrivacyRefusalError, ValidationError
from app.query_api import aggregate


def _audit_rows(db_path: Path) -> list[tuple[object, ...]]:
    conn = connect_read_only(db_path)
    try:
        return conn.execute(
            "SELECT action, result, cause, details FROM query_audit ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def _details(raw: object) -> dict[str, object]:
    return json.loads(raw) if isinstance(raw, str) else dict(raw)  # type: ignore[arg-type]


def test_validate_group_by_whitelist() -> None:
    for value in ("diagnosis", "drug", "lab"):
        assert aggregate.validate_group_by(value) == value
    for bad in ("", "patients", "conditions", "DIAGNOSIS", None, 7):
        with pytest.raises(ValidationError):
            aggregate.validate_group_by(bad)


def test_validate_filters_normalizes_whitelisted_values() -> None:
    diagnosis = aggregate.validate_filters(
        "diagnosis",
        {"code": " 44054006 ", "date_from": "2024-01-01", "date_to": "2024-12-31"},
    )
    assert diagnosis == {
        "code": "44054006",
        "date_from": date(2024, 1, 1),
        "date_to": date(2024, 12, 31),
    }
    drug = aggregate.validate_filters(
        "drug", {"rxnorm_code": "6809", "metformin_only": True, "date_from": "2024-01-01"}
    )
    assert drug == {
        "rxnorm_code": "6809",
        "metformin_only": True,
        "date_from": date(2024, 1, 1),
    }
    lab = aggregate.validate_filters(
        "lab",
        {
            "loinc_code": "4548-4",
            "unit": " % ",
            "min_value": "5.7",
            "max_value": 10,
            "date_from": "2024-01-01",
        },
    )
    assert lab == {
        "loinc_code": "4548-4",
        "unit": "%",
        "min_value": 5.7,
        "max_value": 10.0,
        "date_from": date(2024, 1, 1),
    }


@pytest.mark.parametrize(
    ("group_by", "filters"),
    [
        ("diagnosis", {"rxnorm_code": "6809"}),
        ("diagnosis", {"unknown": "x"}),
        ("drug", {"code": "44054006"}),
        ("lab", {"code": "44054006"}),
        ("diagnosis", {"code": "44054006' OR '1'='1"}),
        ("diagnosis", {"code": "x" * 33}),
        ("diagnosis", {"code": 44054006}),
        ("diagnosis", {"date_from": "2024-01-01T00:00:00Z"}),
        ("diagnosis", {"date_from": "2023-02-29"}),
        ("diagnosis", {"date_from": "2024-02-01", "date_to": "2024-01-01"}),
        ("drug", {"metformin_only": "true"}),
        ("drug", {"metformin_only": 1}),
        ("lab", {"min_value": "nan"}),
        ("lab", {"max_value": "inf"}),
        ("lab", {"min_value": True}),
        ("lab", {"min_value": 2, "max_value": 1}),
        ("lab", {"unit": "mm Hg"}),
        ("lab", {"unit": ""}),
        ("lab", {"unit": 5}),
    ],
)
def test_validate_filters_rejects_bad_values(
    group_by: str, filters: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        aggregate.validate_filters(group_by, filters)


def test_validate_filters_rejects_non_mapping() -> None:
    with pytest.raises(ValidationError):
        aggregate.validate_filters("diagnosis", ["code"])  # type: ignore[arg-type]


def test_build_aggregate_sql_is_static_and_parameterized() -> None:
    sql, params = aggregate.build_aggregate_sql(
        "diagnosis", {"code": "44054006' OR '1'='1", "date_from": date(2024, 1, 1)}
    )
    assert "FROM conditions" in sql
    assert 'AS "key"' in sql
    assert "COUNT(DISTINCT patient_pseudo)" in sql
    assert "code = ?" in sql
    assert "start_date >= ?" in sql
    assert "44054006' OR '1'='1" not in sql
    assert params == ["44054006' OR '1'='1", date(2024, 1, 1)]

    lab_sql, lab_params = aggregate.build_aggregate_sql(
        "lab", {"loinc_code": "4548-4", "min_value": 5.7}
    )
    assert "FROM observations" in lab_sql
    assert "value_num >= ?" in lab_sql
    assert "4548-4" not in lab_sql
    assert lab_params == ["4548-4", 5.7]


def test_run_aggregate_allowed_diagnosis_and_audit(rich_db: Path) -> None:
    rows = aggregate.run_aggregate(
        rich_db, "diagnosis", {"code": "44054006"}, min_group_size=10
    )

    assert rows == [
        {
            "key": "44054006",
            "label": "Type 2 diabetes mellitus",
            "patient_count": 17,
        }
    ]
    audit_rows = _audit_rows(rich_db)
    assert len(audit_rows) == 1
    action, result, cause, details_raw = audit_rows[0]
    assert (action, result, cause) == ("aggregate_query", "allowed", None)
    details = _details(details_raw)
    assert details == {
        "endpoint": "/api/v1/queries/aggregate",
        "group_by": "diagnosis",
        "filter_keys": ["code"],
        "min_group_size": 10,
    }
    assert "44054006" not in json.dumps(details)


def test_run_aggregate_exact_threshold_ten_is_allowed(rich_db: Path) -> None:
    rows = aggregate.run_aggregate(rich_db, "lab", {"loinc_code": "8462-4"}, 10)
    assert rows == [
        {"key": "8462-4", "label": "Diastolic Blood Pressure", "patient_count": 10}
    ]
    assert _audit_rows(rich_db)[0][1:3] == ("allowed", None)


@pytest.mark.parametrize(
    ("group_by", "filters"),
    [
        ("diagnosis", {}),
        ("drug", {}),
        ("lab", {}),
        ("lab", {"loinc_code": "QALY"}),
        ("drug", {"metformin_only": False}),
    ],
)
def test_run_aggregate_refuses_whole_query_for_small_cell(
    rich_db: Path, group_by: str, filters: dict[str, object]
) -> None:
    with pytest.raises(PrivacyRefusalError) as caught:
        aggregate.run_aggregate(rich_db, group_by, filters, min_group_size=10)

    assert caught.value.cause == "k_anonymity"
    assert caught.value.detail == "count below minimum group size"
    audit_rows = _audit_rows(rich_db)
    assert len(audit_rows) == 1
    action, result, cause, details_raw = audit_rows[0]
    assert (action, result, cause) == ("aggregate_query", "denied", "k_anonymity")
    details = _details(details_raw)
    assert details["group_by"] == group_by
    assert details["filter_keys"] == sorted(filters)
    assert "patient_count" not in details
    assert "count" not in details


def test_run_aggregate_empty_result_is_allowed(rich_db: Path) -> None:
    rows = aggregate.run_aggregate(rich_db, "diagnosis", {"code": "NO_SUCH_CODE"}, 10)
    assert rows == []
    action, result, cause, _details_raw = _audit_rows(rich_db)[0]
    assert (action, result, cause) == ("aggregate_query", "allowed", None)


def test_run_aggregate_drug_and_lab_filter_semantics(rich_db: Path) -> None:
    metformin = aggregate.run_aggregate(rich_db, "drug", {"metformin_only": True}, 10)
    assert metformin == [
        {
            "key": "metformin hcl 500 mg",
            "label": "metformin hcl 500 mg",
            "patient_count": 17,
        }
    ]
    by_rxnorm = aggregate.run_aggregate(rich_db, "drug", {"rxnorm_code": "6809"}, 10)
    assert by_rxnorm == metformin

    bp = aggregate.run_aggregate(
        rich_db,
        "lab",
        {
            "loinc_code": "8462-4",
            "unit": "mm[Hg]",
            "min_value": 80,
            "max_value": 80,
            "date_from": "2024-02-01",
            "date_to": "2024-02-01",
        },
        10,
    )
    assert bp == [
        {"key": "8462-4", "label": "Diastolic Blood Pressure", "patient_count": 10}
    ]


def test_run_aggregate_validation_refusal_is_audited_without_raw_input(
    rich_db: Path,
) -> None:
    raw_value = "RAW-SECRET' OR 1=1"
    with pytest.raises(ValidationError):
        aggregate.run_aggregate(rich_db, "diagnosis", {"code": raw_value}, 10)

    audit_rows = _audit_rows(rich_db)
    assert len(audit_rows) == 1
    action, result, cause, details_raw = audit_rows[0]
    assert (action, result, cause) == ("aggregate_query", "denied", "validation")
    details = _details(details_raw)
    assert details == {
        "endpoint": "/api/v1/queries/aggregate",
        "min_group_size": 10,
    }
    assert raw_value not in json.dumps(details)

    with pytest.raises(ValidationError):
        aggregate.run_aggregate(rich_db, "patients", {}, 10)
    second = _audit_rows(rich_db)[1]
    assert second[1:3] == ("denied", "validation")
    assert "patients" not in json.dumps(_details(second[3]))


def test_run_aggregate_missing_db_does_not_create_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.duckdb"
    with pytest.raises(DatabaseUnavailableError):
        aggregate.run_aggregate(missing, "diagnosis", {}, 10)
    assert not missing.exists()


def test_concurrent_aggregate_reads_and_audit_writes_are_serialized(
    rich_db: Path,
) -> None:
    def run_once(_index: int) -> list[dict[str, object]]:
        return aggregate.run_aggregate(
            rich_db, "diagnosis", {"code": "44054006"}, min_group_size=10
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run_once, range(12)))

    assert all(result[0]["patient_count"] == 17 for result in results)
    audit_rows = _audit_rows(rich_db)
    assert len(audit_rows) == 12
    assert all(row[0:3] == ("aggregate_query", "allowed", None) for row in audit_rows)
