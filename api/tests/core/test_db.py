"""DuckDB helpers: schema, constraints, read-only access, transactions, lock."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from app.core.db import (
    DEFAULT_THREADS,
    connect_read_only,
    connect_write,
    load_schema,
    process_lock,
    transaction,
)
from app.core.errors import DatabaseUnavailableError, ValidationError

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "db" / "schema"
EXPECTED_TABLES = {
    "patients",
    "conditions",
    "medications",
    "observations",
    "ingest_issues",
    "query_audit",
    "ingest_runs",
}


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "clinical.duckdb"
    conn = connect_write(path)
    try:
        files = load_schema(conn, SCHEMA_DIR)
        assert [item.name for item in files] == [
            "001_ingest_and_query_audit.sql",
            "002_clinical.sql",
        ]
    finally:
        conn.close()
    return path


def test_schema_creates_all_tables_and_sequences(db_path: Path) -> None:
    conn = connect_read_only(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'main'"
            ).fetchall()
        }
        sequences = {
            row[0] for row in conn.execute("SELECT sequence_name FROM duckdb_sequences()").fetchall()
        }
    finally:
        conn.close()

    assert EXPECTED_TABLES <= tables
    assert {
        "conditions_condition_id_seq",
        "medications_medication_id_seq",
        "observations_observation_id_seq",
        "ingest_issues_id_seq",
        "query_audit_id_seq",
        "ingest_runs_id_seq",
    } <= sequences


def test_ids_defaults_checks_and_fk(db_path: Path) -> None:
    conn = connect_write(db_path)
    try:
        conn.execute(
            "INSERT INTO patients (patient_pseudo, birth_date) VALUES (?, ?)",
            ["PAT-TEST000001", "1980-01-02"],
        )
        conn.execute(
            "INSERT INTO medications "
            "(patient_pseudo, encounter_pseudo, start_date, rxnorm_code, drug_name) "
            "VALUES (?, ?, ?, ?, ?)",
            ["PAT-TEST000001", "ENC-TEST000001", "2020-01-02", "6809", "metformin hcl"],
        )
        medication_id, is_metformin = conn.execute(
            "SELECT medication_id, is_metformin FROM medications"
        ).fetchone()
        assert medication_id == 1
        assert is_metformin is False

        conn.execute(
            "INSERT INTO query_audit (action, result) VALUES (?, ?)",
            ["aggregate_query", "allowed"],
        )
        details = conn.execute("SELECT details FROM query_audit").fetchone()[0]
        assert details == "{}"

        with pytest.raises(duckdb.Error):
            conn.execute(
                "INSERT INTO patients (patient_pseudo, birth_date) VALUES (?, ?)",
                ["PAT-TEST000001", "1981-01-02"],
            )
        with pytest.raises(duckdb.Error):
            conn.execute(
                "INSERT INTO conditions "
                "(patient_pseudo, encounter_pseudo, start_date, code, description) "
                "VALUES (?, ?, ?, ?, ?)",
                ["PAT-UNKNOWN0001", "ENC-TEST000001", "2020-01-02", "44054006", "Type 2 diabetes"],
            )
        with pytest.raises(duckdb.Error):
            conn.execute(
                "INSERT INTO query_audit (action, result) VALUES (?, ?)",
                ["aggregate_query", "maybe"],
            )
        with pytest.raises(duckdb.Error):
            conn.execute(
                "INSERT INTO observations "
                "(patient_pseudo, obs_date, loinc_code, description) VALUES (?, ?, ?, ?)",
                ["PAT-TEST000001", "2020-01-02", "4548-4", "HbA1c"],
            )
    finally:
        conn.close()


def test_connection_config_is_explicit(db_path: Path) -> None:
    conn = connect_read_only(db_path)
    try:
        threads = conn.execute("SELECT current_setting('threads')").fetchone()[0]
        memory_limit = conn.execute("SELECT current_setting('memory_limit')").fetchone()[0]
    finally:
        conn.close()

    assert int(threads) == DEFAULT_THREADS
    assert memory_limit


def test_read_only_rejects_writes_and_missing_file_is_not_created(tmp_path: Path) -> None:
    db_path = tmp_path / "clinical.duckdb"
    conn = connect_write(db_path)
    load_schema(conn, SCHEMA_DIR)
    conn.close()

    ro_conn = connect_read_only(db_path)
    try:
        with pytest.raises(duckdb.Error):
            ro_conn.execute("CREATE TABLE should_fail (id INTEGER)")
    finally:
        ro_conn.close()

    missing = tmp_path / "missing.duckdb"
    with pytest.raises(DatabaseUnavailableError):
        connect_read_only(missing)
    assert not missing.exists()


def test_transaction_commits_and_rolls_back(db_path: Path) -> None:
    conn = connect_write(db_path)
    try:
        with pytest.raises(RuntimeError):
            with transaction(conn):
                conn.execute(
                    "INSERT INTO patients (patient_pseudo, birth_date) VALUES (?, ?)",
                    ["PAT-ROLLBACK01", "1984-03-04"],
                )
                raise RuntimeError("boom")
        assert conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0] == 0

        with transaction(conn):
            conn.execute(
                "INSERT INTO patients (patient_pseudo, birth_date) VALUES (?, ?)",
                ["PAT-COMMIT0001", "1984-03-04"],
            )
        assert conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0] == 1
    finally:
        conn.close()


def test_process_lock_is_exclusive_and_released(db_path: Path) -> None:
    with process_lock(db_path):
        assert (db_path.parent / (db_path.name + ".lock")).exists()
        with pytest.raises(DatabaseUnavailableError):
            with process_lock(db_path):
                pass

    with process_lock(db_path):
        pass


def test_load_schema_errors(tmp_path: Path) -> None:
    conn = connect_write(tmp_path / "x.duckdb")
    try:
        with pytest.raises(ValidationError):
            load_schema(conn, tmp_path / "missing")
        empty = tmp_path / "empty"
        empty.mkdir()
        with pytest.raises(ValidationError):
            load_schema(conn, empty)
    finally:
        conn.close()


def test_connect_write_creates_parent_directory(tmp_path: Path) -> None:
    nested = tmp_path / "nested" / "dir" / "db.duckdb"
    conn = connect_write(nested)
    conn.close()
    assert nested.is_file()
