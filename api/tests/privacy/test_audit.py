"""Serialized, fail-closed query_audit writes with whitelisted metadata."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.core.db import connect_read_only, connect_write, load_schema
from app.core.errors import DatabaseUnavailableError, ValidationError
from app.privacy import audit

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "db" / "schema"


def _audit_rows(db_path: Path) -> list[tuple[object, ...]]:
    conn = connect_read_only(db_path)
    try:
        return conn.execute(
            'SELECT action, result, cause, details FROM query_audit ORDER BY id'
        ).fetchall()
    finally:
        conn.close()


def _parse_details(raw: object) -> dict[str, object]:
    if isinstance(raw, str):
        return json.loads(raw)
    assert isinstance(raw, dict)
    return raw


def test_allowed_and_denied_rows_store_only_whitelisted_details(
    schema_db_path: Path,
) -> None:
    details = {
        "endpoint": "/api/v1/queries/aggregate",
        "group_by": "diagnosis",
        "filter_keys": ["date_from", "code", "code"],
        "min_group_size": 10,
    }
    audit.record_query_audit(
        schema_db_path,
        "aggregate_query",
        "allowed",
        details=details,
    )
    audit.record_query_audit(
        schema_db_path,
        "metformin_hba1c_query",
        "denied",
        cause="k_anonymity",
    )

    rows = _audit_rows(schema_db_path)
    assert len(rows) == 2
    assert rows[0][:3] == ("aggregate_query", "allowed", None)
    assert _parse_details(rows[0][3]) == {
        "endpoint": "/api/v1/queries/aggregate",
        "group_by": "diagnosis",
        "filter_keys": ["code", "date_from"],
        "min_group_size": 10,
    }
    assert rows[1][:3] == ("metformin_hba1c_query", "denied", "k_anonymity")
    assert _parse_details(rows[1][3]) == {}


@pytest.mark.parametrize(
    "details",
    [
        {"patient_id": "RAW-ID-123"},
        {"filter_values": ["2020-01-02"]},
        {"endpoint": "/api/v1/queries/aggregate with spaces"},
        {"endpoint": "aggregate_query"},
        {"group_by": "diagnosis; DROP TABLE"},
        {"group_by": 7},
        {"filter_keys": "code"},
        {"filter_keys": ["code", "RAW-VALUE-123"]},
        {"filter_keys": [f"k{i}" for i in range(17)]},
        {"min_group_size": 0},
        {"min_group_size": True},
        {"min_group_size": "10"},
        {"endpoint": {"nested": "x"}},
    ],
)
def test_invalid_details_rejected_without_writing(
    schema_db_path: Path, details: object
) -> None:
    with pytest.raises(ValidationError):
        audit.record_query_audit(
            schema_db_path,
            "aggregate_query",
            "allowed",
            details=details,  # type: ignore[arg-type]
        )
    assert _audit_rows(schema_db_path) == []


def test_non_mapping_details_rejected(schema_db_path: Path) -> None:
    with pytest.raises(ValidationError):
        audit.record_query_audit(
            schema_db_path,
            "aggregate_query",
            "allowed",
            details=["not", "a", "mapping"],  # type: ignore[arg-type]
        )
    assert _audit_rows(schema_db_path) == []


@pytest.mark.parametrize(
    ("action", "result", "cause"),
    [
        ("Bad Action", "allowed", None),
        ("aggregate_query", "maybe", None),
        ("aggregate_query", "allowed", "k-anonymity"),
        ("aggregate_query", "allowed", "free text"),
        ("aggregate_query", "allowed", 123),
    ],
)
def test_invalid_action_result_or_cause_rejected(
    schema_db_path: Path, action: str, result: str, cause: object
) -> None:
    with pytest.raises(ValidationError):
        audit.record_query_audit(
            schema_db_path,
            action,
            result,
            cause=cause,  # type: ignore[arg-type]
        )
    assert _audit_rows(schema_db_path) == []


def test_missing_database_fails_closed_without_creating_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.duckdb"
    with pytest.raises(DatabaseUnavailableError):
        audit.record_query_audit(missing, "aggregate_query", "allowed")
    assert not missing.exists()


def test_write_failure_propagates_and_releases_lock(tmp_path: Path) -> None:
    empty = tmp_path / "empty.duckdb"
    conn = connect_write(empty)
    conn.close()

    with pytest.raises(DatabaseUnavailableError):
        audit.record_query_audit(empty, "aggregate_query", "allowed")

    conn = connect_write(empty)
    try:
        load_schema(conn, SCHEMA_DIR)
    finally:
        conn.close()
    audit.record_query_audit(empty, "aggregate_query", "allowed")
    rows = _audit_rows(empty)
    assert len(rows) == 1
    assert rows[0][:3] == ("aggregate_query", "allowed", None)


def test_concurrent_audit_writes_are_serialized(schema_db_path: Path) -> None:
    def write(_index: int) -> None:
        audit.record_query_audit(
            schema_db_path,
            "aggregate_query",
            "allowed",
            details={"group_by": "drug", "min_group_size": 10},
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(16)))

    rows = _audit_rows(schema_db_path)
    assert len(rows) == 16
    assert all(row[:3] == ("aggregate_query", "allowed", None) for row in rows)
    assert all(_parse_details(row[3]) == {"group_by": "drug", "min_group_size": 10} for row in rows)
