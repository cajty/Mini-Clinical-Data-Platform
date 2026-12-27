"""Short-lived read-only DuckDB queries for the query API."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from app.core.db import DB_ACCESS_LOCK, connect_read_only
from app.core.timeutil import isoformat_utc

_ACCEPTED_TABLES = ("patients", "conditions", "medications", "observations")
_COUNT_SQL = (
    "SELECT (SELECT COUNT(*) FROM patients) AS patients, "
    "(SELECT COUNT(*) FROM conditions) AS conditions, "
    "(SELECT COUNT(*) FROM medications) AS medications, "
    "(SELECT COUNT(*) FROM observations) AS observations"
)
_AUDIT_TOTALS_SQL = (
    "SELECT COUNT(*) AS total, "
    "COALESCE(SUM(CASE WHEN result = 'allowed' THEN 1 ELSE 0 END), 0) AS allowed, "
    "COALESCE(SUM(CASE WHEN result = 'denied' THEN 1 ELSE 0 END), 0) AS denied "
    "FROM query_audit"
)
_AUDIT_CAUSES_SQL = (
    "SELECT COALESCE(cause, 'unspecified') AS cause, COUNT(*) AS issue_count "
    "FROM query_audit WHERE result = 'denied' "
    "GROUP BY COALESCE(cause, 'unspecified') ORDER BY cause"
)
_AUDIT_BY_ACTION_SQL = (
    "SELECT action, result, COUNT(*) AS issue_count FROM query_audit "
    "GROUP BY action, result ORDER BY action, result"
)


def _query_raw(
    db_path: Path,
    sql: str,
    params: Sequence[object] = (),
) -> tuple[list[str], list[tuple[object, ...]]]:
    with DB_ACCESS_LOCK:
        conn = connect_read_only(Path(db_path))
        try:
            cursor = conn.execute(sql, list(params))
            columns = [description[0] for description in cursor.description or ()]
            rows = cursor.fetchall()
        finally:
            conn.close()
    return columns, rows


def _fetch_dicts(
    db_path: Path,
    sql: str,
    params: Sequence[object] = (),
) -> list[dict[str, object]]:
    columns, rows = _query_raw(db_path, sql, params)
    return [dict(zip(columns, row, strict=True)) for row in rows]


def _parse_json(value: object) -> object:
    return json.loads(value) if isinstance(value, str) else value


def fetch_aggregate(
    db_path: Path,
    sql: str,
    params: Sequence[object],
) -> list[dict[str, object]]:
    """Execute a validated aggregate SELECT and return dict rows."""
    return _fetch_dicts(db_path, sql, params)


def fetch_count(
    db_path: Path,
    sql: str,
    params: Sequence[object] = (),
) -> int:
    """Execute a scalar count SELECT and return its integer value."""
    rows = _fetch_dicts(db_path, sql, params)
    if not rows:
        return 0
    value = next(iter(rows[0].values()), 0)
    return 0 if value is None else int(value)


def fetch_issue_summary(db_path: Path) -> dict[str, int]:
    """Return issue counts per rule from ingest_issues (counts only)."""
    rows = _fetch_dicts(
        db_path,
        "SELECT rule, COUNT(*) AS issue_count FROM ingest_issues GROUP BY rule ORDER BY rule",
    )
    return {str(row["rule"]): int(row["issue_count"]) for row in rows}


def fetch_last_ingest(db_path: Path) -> dict[str, object] | None:
    """Return last ingest metadata from ingest_runs (filenames/totals only)."""
    rows = _fetch_dicts(
        db_path,
        "SELECT ran_at, source_files, totals FROM ingest_runs ORDER BY id DESC LIMIT 1",
    )
    if not rows:
        return None
    row = rows[0]
    ran_at = row["ran_at"]
    ran_at_text = isoformat_utc(ran_at) if isinstance(ran_at, datetime) else str(ran_at)
    return {
        "ran_at": ran_at_text,
        "source_files": _parse_json(row["source_files"]),
        "totals": _parse_json(row["totals"]),
    }


def fetch_table_counts(db_path: Path) -> dict[str, int]:
    """Return accepted row counts for the four clinical tables."""
    rows = _fetch_dicts(db_path, _COUNT_SQL)
    if not rows:
        return {table: 0 for table in _ACCEPTED_TABLES}
    row = rows[0]
    return {table: int(row[table] or 0) for table in _ACCEPTED_TABLES}


def _as_int(value: object) -> int:
    return 0 if value is None else int(value)  # type: ignore[arg-type]


def _audit_totals(db_path: Path) -> dict[str, int]:
    rows = _fetch_dicts(db_path, _AUDIT_TOTALS_SQL)
    row = next(iter(rows), {})
    return {
        "total": _as_int(row.get("total")),
        "allowed": _as_int(row.get("allowed")),
        "denied": _as_int(row.get("denied")),
    }


def _audit_refusals(db_path: Path) -> dict[str, int]:
    return {
        str(row["cause"]): _as_int(row["issue_count"])
        for row in _fetch_dicts(db_path, _AUDIT_CAUSES_SQL)
    }


def _audit_by_action(db_path: Path) -> dict[str, dict[str, int]]:
    by_action: dict[str, dict[str, int]] = {}
    for row in _fetch_dicts(db_path, _AUDIT_BY_ACTION_SQL):
        action = str(row["action"])
        bucket = by_action.setdefault(action, {"allowed": 0, "denied": 0})
        bucket[str(row["result"])] = _as_int(row["issue_count"])
    return by_action


def fetch_query_audit_summary(db_path: Path) -> dict[str, object]:
    """Return counts-only query audit summary (no request values or details).

    Includes allowed/denied totals, refusal counts by cause, and
    allowed/denied counts per action.
    """
    totals = _audit_totals(db_path)
    return {
        "total": totals["total"],
        "allowed": totals["allowed"],
        "denied": totals["denied"],
        "refusals_by_cause": _audit_refusals(db_path),
        "by_action": _audit_by_action(db_path),
    }
