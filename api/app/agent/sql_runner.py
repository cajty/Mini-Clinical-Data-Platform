"""Guarded DuckDB execution for agent SQL: k-check, read-only, caps, audit."""

from __future__ import annotations

import json
import math
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb

from app.agent.sql_guard import SqlRejected, validate_sql
from app.core.db import DB_ACCESS_LOCK, connect_read_only
from app.core.errors import DatabaseUnavailableError, PrivacyRefusalError
from app.privacy.audit import record_query_audit
from app.privacy.k_anonymity import enforce_min_group

ACTION = "agent_sql_query"
ENDPOINT = "/api/v1/agent/ask"

MAX_ROWS = 200
MAX_RESULT_BYTES = 64_000
QUERY_TIMEOUT_SECONDS = 5.0

_RESTRICTED_CONFIG: dict[str, object] = {
    "enable_external_access": False,
    "autoinstall_known_extensions": False,
    "autoload_known_extensions": False,
    "allow_community_extensions": False,
}


@dataclass(frozen=True)
class QueryResult:
    """Allowed aggregate result; columns and rows only."""

    columns: list[str]
    rows: list[dict[str, object]]


def _audit(
    db_path: Path,
    result: str,
    cause: str | None,
    min_group_size: int,
) -> None:
    record_query_audit(
        db_path,
        ACTION,
        result,
        cause=cause,
        details={"endpoint": ENDPOINT, "min_group_size": min_group_size},
    )


def _deny(db_path: Path, min_group_size: int, error: SqlRejected) -> None:
    cause = {
        "invalid_sql": "sql_rejected",
        "execution_error": "sql_rejected",
        "privacy_refusal": "k_anonymity",
    }.get(error.code, error.code)
    _audit(db_path, "denied", cause, min_group_size)


def _interrupt(conn: duckdb.DuckDBPyConnection) -> None:
    try:
        conn.interrupt()
    except duckdb.Error:
        pass


def _execute(
    db_path: Path, sql: str
) -> tuple[list[str], list[tuple[object, ...]]]:
    with DB_ACCESS_LOCK:
        conn = connect_read_only(db_path, extra_config=_RESTRICTED_CONFIG)
        timer = threading.Timer(QUERY_TIMEOUT_SECONDS, _interrupt, args=(conn,))
        timer.start()
        try:
            cursor = conn.execute(sql)
            columns = [item[0] for item in (cursor.description or ())]
            rows = cursor.fetchmany(MAX_ROWS + 1)
        except duckdb.InterruptException as exc:
            raise SqlRejected("query timed out", code="timeout") from exc
        except duckdb.Error as exc:
            raise SqlRejected("query could not be executed", code="execution_error") from exc
        finally:
            timer.cancel()
            conn.close()
    return columns, rows


def _json_value(value: object) -> object:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise SqlRejected("query returned a non-finite number", code="invalid_result")
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise SqlRejected("query returned a non-finite number", code="invalid_result")
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    raise SqlRejected("query returned an unsupported value", code="invalid_result")


def _patient_count_index(columns: list[str]) -> int:
    indexes = [index for index, name in enumerate(columns) if name.lower() == "patient_count"]
    if len(indexes) != 1:
        raise SqlRejected("query result is missing patient_count", code="invalid_result")
    return indexes[0]


def _check_patient_counts(
    rows: list[tuple[object, ...]], index: int, min_group_size: int
) -> None:
    for row in rows:
        value = row[index]
        if isinstance(value, bool) or not isinstance(value, int):
            raise SqlRejected("patient_count must be an integer", code="invalid_result")
        try:
            enforce_min_group([value], min_group_size)
        except PrivacyRefusalError as exc:
            raise SqlRejected(
                "result is not reportable: it may be zero or below the minimum group size",
                code="privacy_refusal",
            ) from exc


def _convert_rows(
    columns: list[str], rows: list[tuple[object, ...]]
) -> list[dict[str, object]]:
    converted: list[dict[str, object]] = []
    for row in rows:
        converted.append(
            {name: _json_value(value) for name, value in zip(columns, row, strict=True)}
        )
    size = len(json.dumps(converted, separators=(",", ":"), allow_nan=False).encode("utf-8"))
    if size > MAX_RESULT_BYTES:
        raise SqlRejected("query result is too large", code="result_too_large")
    return converted


def _run_checked(
    db_path: Path, sql: str, min_group_size: int
) -> QueryResult:
    columns, rows = _execute(db_path, sql)
    if len(rows) > MAX_ROWS:
        raise SqlRejected("query returned too many rows", code="row_limit")
    index = _patient_count_index(columns)
    _check_patient_counts(rows, index, min_group_size)
    converted = _convert_rows(columns, rows)
    return QueryResult(columns=columns, rows=converted)


def run_sql_query(db_path: Path, sql: str, min_group_size: int) -> QueryResult:
    """Validate and run one agent aggregate query; audit every decision."""
    try:
        validate_sql(sql)
        result = _run_checked(db_path, sql, min_group_size)
    except SqlRejected as exc:
        _deny(db_path, min_group_size, exc)
        raise
    except DatabaseUnavailableError:
        raise
    _audit(db_path, "allowed", None, min_group_size)
    return result
