"""End-to-end ingestion tests: valid/bad fixtures, atomicity, privacy, reuse."""

from __future__ import annotations

import json
import re
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.core.db import connect_read_only, load_schema, process_lock
from app.core.errors import DatabaseUnavailableError, ValidationError
from app.ingestion import pipeline
from app.ingestion.pipeline import SOURCE_FILES, run_pipeline
from app.privacy import pseudonym, row_hash
from app.privacy.date_shift import date_offset
from app.query_api.research import run_research

KEY = "test-ingestion-key"

RAW_SENTINELS = (
    "RAW-PAT-001",
    "RAW-PAT-002",
    "RAW-PAT-003",
    "RAW-PAT-004",
    "RAW-PAT-101",
    "RAW-PAT-102",
    "RAW-PAT-UNKNOWN",
    "RAW-ENC-001",
    "RAW-ENC-002",
    "VALIDFIRST1",
    "VALIDLAST1",
    "111-11-1111",
    "DL-VALID-1",
    "PP-VALID-1",
    "1 Valid Street",
    "Valid Birthplace",
    "RAW-PAYER-SECRET",
    "REASON-1",
    "Reason Secret",
    "BADFIRST1",
    "BADLAST1",
    "555-00-0001",
    "RAW-PAYER-BAD",
    "HIGH",
    "mmol/mol",
    "2023-02-30",
)

TABLES = (
    "patients",
    "conditions",
    "medications",
    "observations",
    "ingest_issues",
    "query_audit",
    "ingest_runs",
)


def _query(db_path: Path, sql: str) -> list[tuple[object, ...]]:
    conn = connect_read_only(db_path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def _json(value: object) -> object:
    return json.loads(value) if isinstance(value, str) else value


def _table_counts(db_path: Path) -> dict[str, int]:
    return {
        table: int(_query(db_path, f"SELECT COUNT(*) FROM {table}")[0][0])
        for table in TABLES
    }


def _dump_all(db_path: Path) -> str:
    chunks: list[str] = []
    for table in TABLES:
        chunks.extend(str(row) for row in _query(db_path, f"SELECT * FROM {table}"))
    return "\n".join(chunks)


def _assert_no_raw_sentinels(text: str) -> None:
    for sentinel in RAW_SENTINELS:
        assert sentinel not in text, sentinel


def _write_alt_dataset(root: Path) -> None:
    root.mkdir(parents=True)
    (root / "patients.csv").write_text(
        "Id,BIRTHDATE\nALT-001,1999-09-09\n", encoding="utf-8"
    )
    (root / "conditions.csv").write_text(
        "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION\n"
        "2024-05-05,,ALT-001,ALT-ENC-1,44054006,Type 2 diabetes mellitus\n",
        encoding="utf-8",
    )
    (root / "medications.csv").write_text(
        "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION\n"
        "2024-05-01,,ALT-001,ALT-ENC-1,6809,Metformin 500 MG\n",
        encoding="utf-8",
    )
    (root / "observations.csv").write_text(
        "DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS\n"
        "2024-05-06,ALT-001,4548-4,Hemoglobin A1c,6.8,%\n",
        encoding="utf-8",
    )


def test_valid_fixture_loads_normalized_pseudonymized_rows(
    valid_dir: Path, tmp_path: Path
) -> None:
    db_path = tmp_path / "valid.duckdb"
    report = run_pipeline(valid_dir, db_path, KEY, reset=True)

    assert report["source_files"] == list(SOURCE_FILES)
    assert report["totals"]["read"] == 16
    assert report["totals"]["accepted"] == 16
    assert report["totals"]["rejected"] == 0
    assert report["totals"]["removed"] == 0
    for name in SOURCE_FILES:
        assert report["files"][name] == {
            "read": 4,
            "accepted": 4,
            "rejected": 0,
            "removed": 0,
        }
    assert report["rule_counts"] == {
        "malformed_row": 0,
        "missing_required": 0,
        "invalid_date": 0,
        "unit_mismatch": 0,
        "non_numeric_value": 0,
        "unknown_patient": 0,
        "duplicate_row": 0,
    }

    p1 = pseudonym.patient_pseudo(KEY, "RAW-PAT-001")
    p2 = pseudonym.patient_pseudo(KEY, "RAW-PAT-002")
    p3 = pseudonym.patient_pseudo(KEY, "RAW-PAT-003")
    p4 = pseudonym.patient_pseudo(KEY, "RAW-PAT-004")
    e1 = pseudonym.encounter_pseudo(KEY, "RAW-ENC-001")

    patients = {
        str(row[0]): row[1:]
        for row in _query(
            db_path,
            "SELECT patient_pseudo, birth_date, death_date, gender, race, ethnicity "
            "FROM patients",
        )
    }
    assert set(patients) == {p1, p2, p3, p4}
    assert patients[p1] == (date(1980, 1, 1), None, "F", "white", "nonhispanic")
    assert patients[p2][1] == date(2024, 1, 1)
    assert patients[p3][0] == date(1990, 12, 31)
    assert patients[p4][0] == date(2000, 2, 29)

    conditions = _query(
        db_path,
        "SELECT patient_pseudo, encounter_pseudo, start_date, stop_date, code, description "
        "FROM conditions ORDER BY start_date",
    )
    assert len(conditions) == 4
    assert conditions[0][0:5] == (p1, e1, date(2024, 1, 10), None, "44054006")
    assert conditions[1][3] == date(2024, 2, 10)
    assert conditions[2][2] == date(2024, 3, 5)
    assert conditions[2][5] == "Type 2 diabetes mellitus"

    medications = _query(
        db_path,
        "SELECT patient_pseudo, encounter_pseudo, start_date, stop_date, rxnorm_code, "
        "drug_name, is_metformin FROM medications ORDER BY start_date",
    )
    assert len(medications) == 4
    assert medications[0] == (p1, e1, date(2024, 1, 16), None, "6809", "metformin hcl 500 mg", True)
    assert medications[1][2:5] == (date(2024, 2, 5), date(2024, 2, 15), "161")
    assert medications[1][5:] == ("ibuprofen 200 mg oral tablet", False)
    assert medications[2][5:] == ("metformin er 500 mg", True)
    assert medications[3][2] == date(2024, 4, 2)

    observations = _query(
        db_path,
        "SELECT patient_pseudo, encounter_pseudo, obs_date, loinc_code, description, "
        "value_num, value_text, unit FROM observations ORDER BY obs_date",
    )
    assert len(observations) == 4
    assert observations[0][0:4] == (p1, None, date(2024, 1, 20), "4548-4")
    assert observations[0][5:] == (6.4, None, "%")
    assert observations[1][3:] == ("8462-4", "Diastolic Blood Pressure", 82.0, None, "mm[Hg]")
    assert observations[2][1] is None
    assert observations[2][3:] == ("72166-2", "Tobacco smoking status NHIS", None, "Never smoker", None)
    assert observations[3][3:] == ("QALY", "QALY", 1.5, None, "a")

    assert _query(db_path, "SELECT COUNT(*) FROM ingest_issues")[0][0] == 0
    run = _query(db_path, "SELECT source_files, totals, rule_counts FROM ingest_runs")
    assert len(run) == 1
    assert _json(run[0][0]) == list(SOURCE_FILES)
    run_totals = _json(run[0][1])
    assert run_totals["read"] == 16
    assert run_totals["by_file"] == report["files"]
    assert _json(run[0][2]) == report["rule_counts"]

    indexes = {row[0] for row in _query(db_path, "SELECT index_name FROM duckdb_indexes()")}
    assert {
        "idx_conditions_patient_code",
        "idx_medications_patient_metformin",
        "idx_observations_patient_loinc_date",
        "idx_ingest_issues_rule_action",
        "idx_query_audit_at",
    } <= indexes

    _assert_no_raw_sentinels(_dump_all(db_path))


def test_bad_fixture_report_and_issue_ledger(bad_dir: Path, tmp_path: Path) -> None:
    db_path = tmp_path / "bad.duckdb"
    report = run_pipeline(bad_dir, db_path, KEY, reset=True)

    cells = "observations.csv"
    assert report["totals"]["read"] == 33
    assert report["totals"]["accepted"] == 9
    assert report["totals"]["rejected"] == 20
    assert report["totals"]["removed"] == 4
    expected_files = {
        "patients.csv": {"read": 6, "accepted": 2, "rejected": 3, "removed": 1},
        "conditions.csv": {"read": 8, "accepted": 2, "rejected": 5, "removed": 1},
        "medications.csv": {"read": 6, "accepted": 2, "rejected": 3, "removed": 1},
        cells: {"read": 13, "accepted": 3, "rejected": 9, "removed": 1},
    }
    assert report["files"] == expected_files
    assert report["totals"]["by_file"] == expected_files
    expected_rules = {
        "malformed_row": 2,
        "missing_required": 5,
        "invalid_date": 4,
        "unit_mismatch": 3,
        "non_numeric_value": 2,
        "unknown_patient": 4,
        "duplicate_row": 4,
    }
    assert report["rule_counts"] == expected_rules

    rows = _query(
        db_path,
        "SELECT source_file, row_number, rule, action, reason, row_ref "
        "FROM ingest_issues ORDER BY source_file, row_number",
    )
    expected_issues = {
        ("patients.csv", 2, "duplicate_row", "removed"),
        ("patients.csv", 4, "missing_required", "rejected"),
        ("patients.csv", 5, "invalid_date", "rejected"),
        ("patients.csv", 6, "missing_required", "rejected"),
        ("conditions.csv", 2, "duplicate_row", "removed"),
        ("conditions.csv", 3, "unknown_patient", "rejected"),
        ("conditions.csv", 4, "unknown_patient", "rejected"),
        ("conditions.csv", 5, "missing_required", "rejected"),
        ("conditions.csv", 6, "invalid_date", "rejected"),
        ("conditions.csv", 7, "malformed_row", "rejected"),
        ("medications.csv", 2, "duplicate_row", "removed"),
        ("medications.csv", 3, "unknown_patient", "rejected"),
        ("medications.csv", 4, "missing_required", "rejected"),
        ("medications.csv", 5, "invalid_date", "rejected"),
        ("observations.csv", 2, "unit_mismatch", "rejected"),
        ("observations.csv", 3, "unit_mismatch", "rejected"),
        ("observations.csv", 4, "non_numeric_value", "rejected"),
        ("observations.csv", 5, "duplicate_row", "removed"),
        ("observations.csv", 6, "unknown_patient", "rejected"),
        ("observations.csv", 7, "non_numeric_value", "rejected"),
        ("observations.csv", 8, "unit_mismatch", "rejected"),
        ("observations.csv", 11, "missing_required", "rejected"),
        ("observations.csv", 12, "invalid_date", "rejected"),
        ("observations.csv", 13, "malformed_row", "rejected"),
    }
    assert {(str(r[0]), int(r[1]), str(r[2]), str(r[3])) for r in rows} == expected_issues
    for source_file, row_number, _rule, _action, reason, row_ref in rows:
        assert str(reason)
        assert re.fullmatch(r"[0-9a-f]{64}", str(row_ref))
        assert row_ref == row_hash.row_reference(str(source_file), int(row_number))
    _assert_no_raw_sentinels("\n".join(str(r[4]) + " " + str(r[5]) for r in rows))

    counts = _table_counts(db_path)
    assert counts["patients"] == 2
    assert counts["conditions"] == 2
    assert counts["medications"] == 2
    assert counts["observations"] == 3
    assert counts["ingest_issues"] == 24

    obs = _query(
        db_path,
        "SELECT loinc_code, value_num, value_text, unit FROM observations ORDER BY loinc_code",
    )
    assert (obs[0][0], obs[0][1], obs[0][2], obs[0][3]) == ("4548-4", 6.4, None, "%")
    assert (obs[1][0], obs[1][1], obs[1][2], obs[1][3]) == ("72166-2", None, "Never smoker", None)
    assert (obs[2][0], obs[2][1], obs[2][2], obs[2][3]) == ("QALY", 1.5, None, "a")

    run = _query(db_path, "SELECT source_files, totals, rule_counts FROM ingest_runs")
    assert _json(run[0][0]) == list(SOURCE_FILES)
    assert _json(run[0][2]) == expected_rules
    _assert_no_raw_sentinels(_dump_all(db_path))


def test_reset_semantics_and_idempotent_rebuild(valid_dir: Path, tmp_path: Path) -> None:
    db_path = tmp_path / "rebuild.duckdb"
    first = run_pipeline(valid_dir, db_path, KEY)
    baseline = _table_counts(db_path)

    with pytest.raises(ValidationError):
        run_pipeline(valid_dir, db_path, KEY)
    assert _table_counts(db_path) == baseline

    second = run_pipeline(valid_dir, db_path, KEY, reset=True)
    assert second == first
    assert _table_counts(db_path) == baseline
    assert not (tmp_path / "rebuild.duckdb.tmp").exists()
    assert not (tmp_path / "rebuild.duckdb.wal").exists()


def test_missing_file_or_header_preserves_existing_database(
    valid_dir: Path, tmp_path: Path
) -> None:
    target = tmp_path / "target.duckdb"
    run_pipeline(valid_dir, target, KEY)
    baseline = _table_counts(target)

    missing = tmp_path / "missing"
    shutil.copytree(valid_dir, missing)
    (missing / "medications.csv").unlink()
    with pytest.raises(ValidationError):
        run_pipeline(missing, target, KEY, reset=True)
    assert _table_counts(target) == baseline

    broken = tmp_path / "broken_header"
    shutil.copytree(valid_dir, broken)
    conditions = broken / "conditions.csv"
    conditions.write_text(
        conditions.read_text(encoding="utf-8").replace("ENCOUNTER,", ""),
        encoding="utf-8",
    )
    with pytest.raises(ValidationError) as caught:
        run_pipeline(broken, target, KEY, reset=True)
    assert "ENCOUNTER" in caught.value.detail
    assert _table_counts(target) == baseline
    assert not (tmp_path / "target.duckdb.tmp").exists()
    assert not (tmp_path / "target.duckdb.wal").exists()


def test_mid_run_failure_rolls_back_temp_and_preserves_target(
    valid_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "target.duckdb"
    run_pipeline(valid_dir, target, KEY)
    baseline = _table_counts(target)

    def boom(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline.repo, "insert_observations", boom)
    with pytest.raises(RuntimeError):
        run_pipeline(valid_dir, target, KEY, reset=True)

    assert _table_counts(target) == baseline
    assert not (tmp_path / "target.duckdb.tmp").exists()
    assert not (tmp_path / "target.duckdb.wal").exists()
    with process_lock(target):
        pass


def test_process_lock_blocks_pipeline(valid_dir: Path, tmp_path: Path) -> None:
    target = tmp_path / "locked.duckdb"
    with process_lock(target):
        with pytest.raises(DatabaseUnavailableError):
            run_pipeline(valid_dir, target, KEY, reset=True)
    assert not target.exists()


def test_missing_hmac_key_refused(valid_dir: Path, tmp_path: Path) -> None:
    target = tmp_path / "no-key.duckdb"
    for bad_key in ("", "   "):
        with pytest.raises(ValidationError):
            run_pipeline(valid_dir, target, bad_key, reset=True)
        assert not target.exists()


def test_schema_with_phi_column_refused(valid_dir: Path, tmp_path: Path) -> None:
    schema_dir = tmp_path / "bad_schema"
    schema_dir.mkdir()
    conn = None
    try:
        target = tmp_path / "schema_check.duckdb"
        conn = pipeline.connect_write(target)
        conn.execute("CREATE TABLE patients (patient_pseudo VARCHAR, first VARCHAR)")
        conn.close()
        # Build a custom schema that adds a forbidden column to verify the guard.
        (schema_dir / "001_bad.sql").write_text(
            "CREATE TABLE IF NOT EXISTS patients (patient_pseudo VARCHAR, first VARCHAR);",
            encoding="utf-8",
        )
        with pytest.raises(ValidationError) as caught:
            run_pipeline(valid_dir, target, KEY, reset=True, schema_dir=schema_dir)
        assert "forbidden" in caught.value.detail
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def test_reusable_with_different_dataset_and_minimal_headers(tmp_path: Path) -> None:
    alt = tmp_path / "another-clinic"
    _write_alt_dataset(alt)
    target = tmp_path / "alt.duckdb"

    report = run_pipeline(alt, target, KEY, reset=True)

    assert report["totals"]["accepted"] == 4
    assert report["totals"]["rejected"] == 0
    assert _table_counts(target)["patients"] == 1
    expected_pseudo = pseudonym.patient_pseudo(KEY, "ALT-001")
    assert _query(target, "SELECT patient_pseudo FROM patients") == [(expected_pseudo,)]
    assert _query(target, "SELECT birth_date FROM patients")[0][0] == date(1999, 9, 9)
    assert _query(target, "SELECT drug_name FROM medications")[0][0] == "metformin 500 mg"


def test_load_schema_helper_applies_project_schema(tmp_path: Path) -> None:
    db_path = tmp_path / "schema.duckdb"
    conn = pipeline.connect_write(db_path)
    try:
        files = load_schema(conn, pipeline.DEFAULT_SCHEMA_DIR)
    finally:
        conn.close()
    assert [path.name for path in files] == [
        "001_ingest_and_query_audit.sql",
        "002_clinical.sql",
    ]


def test_empty_data_folder_refused(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    target = tmp_path / "empty.duckdb"
    with pytest.raises(ValidationError) as caught:
        run_pipeline(empty, target, KEY, reset=True)
    assert "missing source file" in caught.value.detail
    assert not target.exists()


def _fetch(db_path: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    conn = connect_read_only(db_path)
    try:
        return conn.execute(sql, list(params)).fetchall()
    finally:
        conn.close()


def test_optional_date_shifting_preserves_intervals_and_research_answer(
    valid_dir: Path, tmp_path: Path
) -> None:
    plain = tmp_path / "plain.duckdb"
    shifted = tmp_path / "shifted.duckdb"
    plain_report = run_pipeline(valid_dir, plain, KEY, reset=True)
    shifted_report = run_pipeline(valid_dir, shifted, KEY, reset=True, shift_dates=True)
    assert shifted_report == plain_report

    p1 = pseudonym.patient_pseudo(KEY, "RAW-PAT-001")
    p2 = pseudonym.patient_pseudo(KEY, "RAW-PAT-002")
    off1 = date_offset(p1)
    off2 = date_offset(p2)

    plain_birth = _fetch(plain, "SELECT birth_date FROM patients WHERE patient_pseudo = ?", (p1,))[0][0]
    shifted_birth = _fetch(shifted, "SELECT birth_date FROM patients WHERE patient_pseudo = ?", (p1,))[0][0]
    assert shifted_birth == plain_birth + timedelta(days=off1)

    plain_death = _fetch(plain, "SELECT death_date FROM patients WHERE patient_pseudo = ?", (p2,))[0][0]
    shifted_death = _fetch(shifted, "SELECT death_date FROM patients WHERE patient_pseudo = ?", (p2,))[0][0]
    assert shifted_death == plain_death + timedelta(days=off2)

    for field, table, date_column in (
        ("start_date", "conditions", "start_date"),
        ("stop_date", "conditions", "stop_date"),
    ):
        plain_value = _fetch(
            plain,
            f"SELECT {date_column} FROM {table} WHERE patient_pseudo = ? AND start_date = ?",
            (p2, date(2024, 2, 1)),
        )[0][0]
        shifted_value = _fetch(
            shifted,
            f"SELECT {date_column} FROM {table} WHERE patient_pseudo = ? AND start_date = ?",
            (p2, date(2024, 2, 1) + timedelta(days=off2)),
        )[0][0]
        assert shifted_value == plain_value + timedelta(days=off2)

    plain_cond = _fetch(
        plain,
        "SELECT start_date, stop_date FROM conditions WHERE patient_pseudo = ? AND code = '38341003'",
        (p2,),
    )[0]
    shifted_cond = _fetch(
        shifted,
        "SELECT start_date, stop_date FROM conditions WHERE patient_pseudo = ? AND code = '38341003'",
        (p2,),
    )[0]
    assert shifted_cond[0] == plain_cond[0] + timedelta(days=off2)
    assert shifted_cond[1] == plain_cond[1] + timedelta(days=off2)
    assert shifted_cond[1] - shifted_cond[0] == plain_cond[1] - plain_cond[0]

    plain_med = _fetch(
        plain,
        "SELECT start_date, stop_date FROM medications WHERE patient_pseudo = ? AND rxnorm_code = '161'",
        (p2,),
    )[0]
    shifted_med = _fetch(
        shifted,
        "SELECT start_date, stop_date FROM medications WHERE patient_pseudo = ? AND rxnorm_code = '161'",
        (p2,),
    )[0]
    assert shifted_med[0] == plain_med[0] + timedelta(days=off2)
    assert shifted_med[1] == plain_med[1] + timedelta(days=off2)
    assert shifted_med[1] - shifted_med[0] == plain_med[1] - plain_med[0]

    plain_obs = _fetch(
        plain,
        "SELECT obs_date FROM observations WHERE patient_pseudo = ? AND loinc_code = '8462-4'",
        (p2,),
    )[0][0]
    shifted_obs = _fetch(
        shifted,
        "SELECT obs_date FROM observations WHERE patient_pseudo = ? AND loinc_code = '8462-4'",
        (p2,),
    )[0][0]
    assert shifted_obs == plain_obs + timedelta(days=off2)

    assert run_research(plain, min_group_size=1) == run_research(shifted, min_group_size=1) == 1
