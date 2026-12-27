"""DuckDB writes for normalized clinical tables and the ingest issue ledger."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.db import load_schema as _load_schema

if TYPE_CHECKING:
    from duckdb import DuckDBPyConnection

BATCH_SIZE = 5000

_PATIENT_FIELDS = ("patient_pseudo", "birth_date", "death_date", "gender", "race", "ethnicity")
_CONDITION_FIELDS = (
    "patient_pseudo",
    "encounter_pseudo",
    "start_date",
    "stop_date",
    "code",
    "description",
)
_MEDICATION_FIELDS = (
    "patient_pseudo",
    "encounter_pseudo",
    "start_date",
    "stop_date",
    "rxnorm_code",
    "drug_name",
    "is_metformin",
)
_OBSERVATION_FIELDS = (
    "patient_pseudo",
    "encounter_pseudo",
    "obs_date",
    "loinc_code",
    "description",
    "value_num",
    "value_text",
    "unit",
)
_ISSUE_FIELDS = ("source_file", "row_number", "rule", "reason", "action", "row_ref")

_INSERT_INGEST_RUN = (
    "INSERT INTO ingest_runs (source_files, totals, rule_counts) "
    "VALUES (CAST(? AS JSON), CAST(? AS JSON), CAST(? AS JSON))"
)

# Secondary indexes are created only after bulk load (PRD DuckDB tune-up).
_INDEX_SQL: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_conditions_patient_code "
    "ON conditions (patient_pseudo, code)",
    "CREATE INDEX IF NOT EXISTS idx_medications_patient_metformin "
    "ON medications (patient_pseudo, is_metformin, start_date)",
    "CREATE INDEX IF NOT EXISTS idx_medications_drug_name ON medications (drug_name)",
    "CREATE INDEX IF NOT EXISTS idx_observations_patient_loinc_date "
    "ON observations (patient_pseudo, loinc_code, obs_date)",
    "CREATE INDEX IF NOT EXISTS idx_observations_loinc_code ON observations (loinc_code)",
    "CREATE INDEX IF NOT EXISTS idx_ingest_issues_rule_action ON ingest_issues (rule, action)",
    "CREATE INDEX IF NOT EXISTS idx_ingest_issues_file_row "
    "ON ingest_issues (source_file, row_number)",
    'CREATE INDEX IF NOT EXISTS idx_query_audit_at ON query_audit ("at")',
)


def load_schema(conn: DuckDBPyConnection, schema_dir: Path) -> list[Path]:
    """Apply ordered DuckDB schema files via the shared core loader."""
    return _load_schema(conn, schema_dir)


def _insert_rows(
    conn: DuckDBPyConnection,
    table: str,
    fields: Sequence[str],
    rows: Sequence[Mapping[str, object]],
) -> int:
    if not rows:
        return 0
    params = [tuple(row[field] for field in fields) for row in rows]
    for start in range(0, len(params), BATCH_SIZE):
        appender = conn.appender(table, columns=list(fields))
        appender.append_rows(params[start : start + BATCH_SIZE])
        appender.flush()
        del appender
    return len(params)


def insert_patients(conn: DuckDBPyConnection, rows: Sequence[Mapping[str, object]]) -> int:
    """Insert pseudonymized patients; return inserted row count."""
    return _insert_rows(conn, "patients", _PATIENT_FIELDS, rows)


def insert_conditions(conn: DuckDBPyConnection, rows: Sequence[Mapping[str, object]]) -> int:
    """Insert normalized conditions; return inserted row count."""
    return _insert_rows(conn, "conditions", _CONDITION_FIELDS, rows)


def insert_medications(conn: DuckDBPyConnection, rows: Sequence[Mapping[str, object]]) -> int:
    """Insert normalized medications; return inserted row count."""
    return _insert_rows(conn, "medications", _MEDICATION_FIELDS, rows)


def insert_observations(conn: DuckDBPyConnection, rows: Sequence[Mapping[str, object]]) -> int:
    """Insert normalized observations; return inserted row count."""
    return _insert_rows(conn, "observations", _OBSERVATION_FIELDS, rows)


def record_issues(conn: DuckDBPyConnection, issues: Sequence[Mapping[str, object]]) -> int:
    """Insert a batch of ingest issue rows; return number written."""
    return _insert_rows(conn, "ingest_issues", _ISSUE_FIELDS, issues)


def record_ingest_run(
    conn: DuckDBPyConnection,
    source_files: Sequence[str],
    totals: Mapping[str, object],
    rule_counts: Mapping[str, int],
) -> None:
    """Store last-ingest metadata (filenames + counts only, no paths/raw values)."""
    params = [
        json.dumps(list(source_files), separators=(",", ":")),
        json.dumps(totals, sort_keys=True, separators=(",", ":")),
        json.dumps(rule_counts, sort_keys=True, separators=(",", ":")),
    ]
    conn.execute(_INSERT_INGEST_RUN, params)


def create_indexes(conn: DuckDBPyConnection) -> None:
    """Create secondary indexes after bulk load."""
    for sql in _INDEX_SQL:
        conn.execute(sql)
