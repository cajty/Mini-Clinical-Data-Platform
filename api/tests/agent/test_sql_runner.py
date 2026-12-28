"""Guarded runner: read-only execution, k-anonymity, caps, fail-closed audit."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest

from app.agent import sql_runner
from app.agent.sql_guard import SqlRejected
from app.agent.sql_runner import QueryResult, run_sql_query
from app.core.errors import DatabaseUnavailableError

COUNT_EXPR = "COUNT(DISTINCT p.patient_pseudo) AS patient_count"


def _audit_rows(db_path: Path) -> list[tuple[object, ...]]:
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        return conn.execute(
            "SELECT action, result, cause, CAST(details AS VARCHAR) "
            "FROM query_audit ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def test_allowed_query_returns_rows_and_audits(agent_db: Path) -> None:
    sql = f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    result = run_sql_query(agent_db, sql, 3)

    assert isinstance(result, QueryResult)
    assert result.columns == ["gender", "patient_count"]
    assert result.rows == [
        {"gender": "F", "patient_count": 3},
        {"gender": "M", "patient_count": 3},
    ]
    rows = _audit_rows(agent_db)
    assert rows == [
        (
            "agent_sql_query",
            "allowed",
            None,
            '{"endpoint":"/api/v1/agent/ask","min_group_size":3}',
        )
    ]


def test_small_group_refuses_whole_query_without_counts(agent_db: Path) -> None:
    sql = (
        f"SELECT c.description AS diagnosis, {COUNT_EXPR} "
        "FROM conditions c JOIN patients p ON p.patient_pseudo = c.patient_pseudo "
        "GROUP BY c.description"
    )
    with pytest.raises(SqlRejected) as info:
        run_sql_query(agent_db, sql, 3)

    assert info.value.code == "privacy_refusal"
    assert "2" not in info.value.message
    assert "3" not in info.value.message
    rows = _audit_rows(agent_db)
    assert rows[0][1:3] == ("denied", "k_anonymity")
    assert "Condition" not in rows[0][3]


def test_boundary_group_size_is_allowed(agent_db: Path) -> None:
    sql = f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    result = run_sql_query(agent_db, sql, 3)
    assert {row["patient_count"] for row in result.rows} == {3}


def test_empty_result_is_allowed(agent_db: Path) -> None:
    sql = (
        f"SELECT c.description AS diagnosis, {COUNT_EXPR} "
        "FROM conditions c JOIN patients p ON p.patient_pseudo = c.patient_pseudo "
        "WHERE c.code = 'DOES-NOT-EXIST' GROUP BY c.description"
    )
    result = run_sql_query(agent_db, sql, 3)
    assert result.rows == []
    assert _audit_rows(agent_db)[0][1] == "allowed"


def test_invalid_sql_is_audited_without_text(agent_db: Path) -> None:
    sql = "SELECT p.gender AS gender FROM patients p WHERE p.gender = 'SECRET-VALUE'"
    with pytest.raises(SqlRejected) as info:
        run_sql_query(agent_db, sql, 3)

    assert info.value.code == "invalid_sql"
    action, result, cause, details = _audit_rows(agent_db)[0]
    assert (action, result, cause) == ("agent_sql_query", "denied", "sql_rejected")
    assert "SECRET-VALUE" not in details
    assert "SELECT" not in details


def test_row_limit_refuses_without_rows(
    agent_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sql_runner, "MAX_ROWS", 1)
    sql = f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    with pytest.raises(SqlRejected) as info:
        run_sql_query(agent_db, sql, 3)
    assert info.value.code == "row_limit"
    assert _audit_rows(agent_db)[0][2] == "row_limit"


def test_result_size_cap(
    agent_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sql_runner, "MAX_RESULT_BYTES", 1)
    sql = f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    with pytest.raises(SqlRejected) as info:
        run_sql_query(agent_db, sql, 3)
    assert info.value.code == "result_too_large"
    assert _audit_rows(agent_db)[0][2] == "result_too_large"


def test_timeout_mapping(agent_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeCursor:
        description = [("patient_count",)]

        def fetchmany(self, _size: int) -> list[tuple[object, ...]]:
            raise duckdb.InterruptException("interrupted")

    class FakeConnection:
        def execute(self, _sql: str) -> FakeCursor:
            return FakeCursor()

        def interrupt(self) -> None:
            return None

        def close(self) -> None:
            return None

    monkeypatch.setattr(sql_runner, "connect_read_only", lambda *_a, **_k: FakeConnection())
    sql = f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    with pytest.raises(SqlRejected) as info:
        run_sql_query(agent_db, sql, 3)
    assert info.value.code == "timeout"
    assert _audit_rows(agent_db)[0][2] == "timeout"


def test_audit_failure_blocks_allowed_result(
    agent_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _fail(*_args: object, **_kwargs: object) -> None:
        raise DatabaseUnavailableError("audit unavailable")

    monkeypatch.setattr(sql_runner, "record_query_audit", _fail)
    sql = f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    with pytest.raises(DatabaseUnavailableError):
        run_sql_query(agent_db, sql, 3)


def test_missing_database_is_unavailable(agent_db: Path) -> None:
    sql = f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    with pytest.raises(DatabaseUnavailableError):
        run_sql_query(agent_db.with_name("missing.duckdb"), sql, 3)


def test_date_buckets_are_json_safe(agent_db: Path) -> None:
    sql = (
        f"SELECT date_trunc('month', o.obs_date) AS month, {COUNT_EXPR} "
        "FROM observations o JOIN patients p ON p.patient_pseudo = o.patient_pseudo "
        "GROUP BY 1"
    )
    result = run_sql_query(agent_db, sql, 3)
    assert result.rows[0]["month"] == "2024-02-01T00:00:00"
    json.dumps(result.rows, allow_nan=False)
