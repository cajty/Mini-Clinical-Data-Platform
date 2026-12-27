"""Orchestrate schema creation and CSV ingestion into a pseudonymized DuckDB file."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.db import connect_write, process_lock, transaction
from app.core.errors import ValidationError
from app.ingestion import repo
from app.ingestion.reader import (
    MALFORMED_ROW_KEY,
    check_columns,
    csv_path,
    iter_csv_rows,
)
from app.normalization.blanks import is_blank, missing_required
from app.normalization.dates import parse_event_date, shift_date
from app.normalization.drugs import is_metformin, normalize_drug_name
from app.normalization.duplicates import is_duplicate, row_fingerprint
from app.normalization.patient_ref import is_known_patient
from app.normalization.registry import (
    RULE_DUPLICATE_ROW,
    RULE_INVALID_DATE,
    RULE_MALFORMED_ROW,
    RULE_MISSING_REQUIRED,
    RULE_NON_NUMERIC_VALUE,
    RULE_UNIT_MISMATCH,
    RULE_UNKNOWN_PATIENT,
    make_issue,
    rule_codes,
)
from app.normalization.units import canonical_unit, parse_numeric, unit_accepted
from app.privacy.date_shift import date_offset
from app.privacy.phi import scan_for_phi, strip_phi
from app.privacy.row_hash import row_reference

if TYPE_CHECKING:
    from duckdb import DuckDBPyConnection

SOURCE_FILES: tuple[str, ...] = (
    "patients.csv",
    "conditions.csv",
    "medications.csv",
    "observations.csv",
)
BATCH_SIZE = 5000
DEFAULT_SCHEMA_DIR = Path(__file__).resolve().parents[3] / "db" / "schema"

_PATIENT_REQUIRED = ("Id", "BIRTHDATE")
_CONDITION_REQUIRED = ("START", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION")
_MEDICATION_REQUIRED = ("START", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION")
_OBSERVATION_REQUIRED = ("DATE", "PATIENT", "CODE", "DESCRIPTION", "VALUE")
_REQUIRED_COLUMNS: dict[str, tuple[str, ...]] = {
    "patients.csv": _PATIENT_REQUIRED,
    "conditions.csv": _CONDITION_REQUIRED,
    "medications.csv": _MEDICATION_REQUIRED,
    "observations.csv": _OBSERVATION_REQUIRED,
}
_DATE_FIELDS: dict[str, tuple[str, ...]] = {
    "patients.csv": ("birth_date", "death_date"),
    "conditions.csv": ("start_date", "stop_date"),
    "medications.csv": ("start_date", "stop_date"),
    "observations.csv": ("obs_date",),
}


class _RowRejected(Exception):
    def __init__(self, rule: str, reason: str, action: str = "rejected") -> None:
        self.rule = rule
        self.reason = reason
        self.action = action
        super().__init__(reason)


def _text(value: object) -> str:
    return "" if value is None else str(value)


def _trimmed(value: object) -> str:
    return _text(value).strip()


def _clean_optional(value: object) -> str | None:
    text = _trimmed(value)
    return text or None


def _require_fields(row: Mapping[str, str], required: Sequence[str]) -> None:
    missing = missing_required(row, required)
    if missing:
        raise _RowRejected(
            RULE_MISSING_REQUIRED,
            "missing required field: " + ", ".join(missing),
        )


def _parse_required_date(raw: str | None, field: str) -> date:
    try:
        return parse_event_date(raw or "")
    except ValueError as exc:
        raise _RowRejected(RULE_INVALID_DATE, f"invalid date field: {field}") from exc


def _parse_optional_date(raw: str | None, field: str) -> date | None:
    if is_blank(raw):
        return None
    return _parse_required_date(raw, field)


def _require_known_patient(row: Mapping[str, str], known_patients: set[str]) -> None:
    if not is_known_patient(_trimmed(row.get("PATIENT")), known_patients):
        raise _RowRejected(RULE_UNKNOWN_PATIENT, "patient reference not found")


def _prepare_patient(
    row: Mapping[str, str], hmac_key: str, known_patients: set[str]
) -> dict[str, object]:
    _require_fields(row, _PATIENT_REQUIRED)
    birth_date = _parse_required_date(row.get("BIRTHDATE"), "BIRTHDATE")
    death_date = _parse_optional_date(row.get("DEATHDATE"), "DEATHDATE")
    safe = strip_phi("patients.csv", row, hmac_key)
    known_patients.add(_trimmed(row.get("Id")))
    return {
        "patient_pseudo": _text(safe.get("patient_pseudo")),
        "birth_date": birth_date,
        "death_date": death_date,
        "gender": _clean_optional(safe.get("GENDER")),
        "race": _clean_optional(safe.get("RACE")),
        "ethnicity": _clean_optional(safe.get("ETHNICITY")),
    }


def _prepare_condition(
    row: Mapping[str, str], hmac_key: str, known_patients: set[str]
) -> dict[str, object]:
    _require_fields(row, _CONDITION_REQUIRED)
    start_date = _parse_required_date(row.get("START"), "START")
    stop_date = _parse_optional_date(row.get("STOP"), "STOP")
    _require_known_patient(row, known_patients)
    safe = strip_phi("conditions.csv", row, hmac_key)
    return {
        "patient_pseudo": _text(safe.get("patient_pseudo")),
        "encounter_pseudo": _text(safe.get("encounter_pseudo")),
        "start_date": start_date,
        "stop_date": stop_date,
        "code": _trimmed(safe.get("CODE")),
        "description": _trimmed(safe.get("DESCRIPTION")),
    }


def _prepare_medication(
    row: Mapping[str, str], hmac_key: str, known_patients: set[str]
) -> dict[str, object]:
    _require_fields(row, _MEDICATION_REQUIRED)
    start_date = _parse_required_date(row.get("START"), "START")
    stop_date = _parse_optional_date(row.get("STOP"), "STOP")
    _require_known_patient(row, known_patients)
    safe = strip_phi("medications.csv", row, hmac_key)
    drug_name = normalize_drug_name(_text(safe.get("DESCRIPTION")))
    return {
        "patient_pseudo": _text(safe.get("patient_pseudo")),
        "encounter_pseudo": _text(safe.get("encounter_pseudo")),
        "start_date": start_date,
        "stop_date": stop_date,
        "rxnorm_code": _trimmed(safe.get("CODE")),
        "drug_name": drug_name,
        "is_metformin": is_metformin(drug_name),
    }


def _observation_value(
    code: str, value: str, raw_unit: object
) -> tuple[float | None, str | None, str | None]:
    canonical = canonical_unit(code)
    if canonical is None:
        unit = _clean_optional(raw_unit)
        number = parse_numeric(value)
        if number is None:
            return None, value, unit
        return number, None, unit
    if not unit_accepted(code, _text(raw_unit)):
        raise _RowRejected(RULE_UNIT_MISMATCH, "unit does not match canonical LOINC unit")
    number = parse_numeric(value)
    if number is None:
        raise _RowRejected(RULE_NON_NUMERIC_VALUE, "registered lab value is not numeric")
    return number, None, canonical


def _prepare_observation(
    row: Mapping[str, str], hmac_key: str, known_patients: set[str]
) -> dict[str, object]:
    _require_fields(row, _OBSERVATION_REQUIRED)
    obs_date = _parse_required_date(row.get("DATE"), "DATE")
    _require_known_patient(row, known_patients)
    safe = strip_phi("observations.csv", row, hmac_key)
    code = _trimmed(safe.get("CODE"))
    value_num, value_text, unit = _observation_value(
        code, _trimmed(safe.get("VALUE")), safe.get("UNITS")
    )
    return {
        "patient_pseudo": _text(safe.get("patient_pseudo")),
        "encounter_pseudo": safe.get("encounter_pseudo"),
        "obs_date": obs_date,
        "loinc_code": code,
        "description": _trimmed(safe.get("DESCRIPTION")),
        "value_num": value_num,
        "value_text": value_text,
        "unit": unit,
    }


class _IngestCounters:
    def __init__(self) -> None:
        self.rule_counts: dict[str, int] = {rule: 0 for rule in rule_codes()}
        self.files: dict[str, dict[str, int]] = {
            name: {"read": 0, "accepted": 0, "rejected": 0, "removed": 0}
            for name in SOURCE_FILES
        }
        self._issues: list[dict[str, object]] = []

    def add_issue(
        self,
        source_file: str,
        row_number: int,
        rule: str,
        reason: str,
        action: str = "rejected",
    ) -> None:
        issue = make_issue(source_file, row_number, rule, reason, action=action)
        issue["row_ref"] = row_reference(source_file, row_number)
        self._issues.append(issue)
        self.rule_counts[rule] += 1
        bucket = "removed" if action == "removed" else "rejected"
        self.files[source_file][bucket] += 1

    def flush_issues(self, conn: DuckDBPyConnection) -> int:
        if not self._issues:
            return 0
        count = repo.record_issues(conn, self._issues)
        self._issues.clear()
        return count

    def report(self) -> dict[str, object]:
        files = {name: dict(stats) for name, stats in self.files.items()}
        totals = {
            key: sum(stats[key] for stats in self.files.values())
            for key in ("read", "accepted", "rejected", "removed")
        }
        totals["by_file"] = files
        return {
            "source_files": list(SOURCE_FILES),
            "totals": totals,
            "files": files,
            "rule_counts": dict(self.rule_counts),
        }


class _FileIngestor:
    def __init__(
        self,
        conn: DuckDBPyConnection,
        source_file: str,
        path: Path,
        *,
        prepare_row: Callable[[Mapping[str, str], str, set[str]], dict[str, object]],
        insert_rows: Callable[[DuckDBPyConnection, Sequence[Mapping[str, object]]], int],
        dedupe_fields: Sequence[str] | None,
        hmac_key: str,
        known_patients: set[str],
        counters: _IngestCounters,
        shift_dates: bool = False,
    ) -> None:
        self._conn = conn
        self._source_file = source_file
        self._path = path
        self._prepare_row = prepare_row
        self._insert_rows = insert_rows
        self._dedupe_fields = dedupe_fields
        self._hmac_key = hmac_key
        self._known_patients = known_patients
        self._counters = counters
        self._shift_dates = shift_dates
        self._date_fields = _DATE_FIELDS[source_file]
        self._stats = counters.files[source_file]
        self._seen: set[str] = set()
        self._batch: list[dict[str, object]] = []

    def run(self) -> None:
        for row_number, raw_row in iter_csv_rows(self._path):
            self._handle_row(row_number, raw_row)
        self._flush_batch()
        self._counters.flush_issues(self._conn)

    def _handle_row(self, row_number: int, raw_row: dict[str, str]) -> None:
        self._stats["read"] += 1
        if MALFORMED_ROW_KEY in raw_row:
            self._counters.add_issue(
                self._source_file, row_number, RULE_MALFORMED_ROW, "row shape does not match header"
            )
            return
        record = self._prepare_record(row_number, raw_row)
        if record is None:
            return
        if self._is_duplicate(record):
            self._counters.add_issue(
                self._source_file,
                row_number,
                RULE_DUPLICATE_ROW,
                "canonical row already seen",
                action="removed",
            )
            return
        self._accept(record)

    def _prepare_record(
        self, row_number: int, row: dict[str, str]
    ) -> dict[str, object] | None:
        try:
            record = self._prepare_row(row, self._hmac_key, self._known_patients)
        except _RowRejected as exc:
            self._counters.add_issue(
                self._source_file, row_number, exc.rule, exc.reason, action=exc.action
            )
            return None
        if self._shift_dates:
            return _shift_record_dates(record, self._date_fields)
        return record

    def _is_duplicate(self, record: dict[str, object]) -> bool:
        key_row = (
            record
            if self._dedupe_fields is None
            else {field: record[field] for field in self._dedupe_fields}
        )
        return is_duplicate(self._seen, row_fingerprint(key_row))

    def _accept(self, record: dict[str, object]) -> None:
        self._batch.append(record)
        self._stats["accepted"] += 1
        if len(self._batch) >= BATCH_SIZE:
            self._flush_batch()

    def _flush_batch(self) -> None:
        if not self._batch:
            return
        self._insert_rows(self._conn, self._batch)
        self._batch.clear()


def _shift_record_dates(
    record: Mapping[str, object], fields: Sequence[str]
) -> dict[str, object]:
    offset = date_offset(str(record["patient_pseudo"]))
    shifted = dict(record)
    for field in fields:
        value = shifted.get(field)
        if isinstance(value, date):
            shifted[field] = shift_date(value, offset)
    return shifted


def _resolve_sources(data_dir: Path) -> dict[str, Path]:
    paths = {filename: csv_path(data_dir, filename) for filename in SOURCE_FILES}
    for filename, path in paths.items():
        check_columns(path, _REQUIRED_COLUMNS[filename])
    return paths


def _run_all_files(
    conn: DuckDBPyConnection,
    source_paths: Mapping[str, Path],
    hmac_key: str,
    known_patients: set[str],
    counters: _IngestCounters,
    shift_dates: bool = False,
) -> None:
    specs: tuple[
        tuple[str, Callable[..., dict[str, object]], Callable[..., int], Sequence[str] | None],
        ...,
    ] = (
        ("patients.csv", _prepare_patient, repo.insert_patients, ("patient_pseudo",)),
        ("conditions.csv", _prepare_condition, repo.insert_conditions, None),
        ("medications.csv", _prepare_medication, repo.insert_medications, None),
        ("observations.csv", _prepare_observation, repo.insert_observations, None),
    )
    for source_file, prepare_row, insert_rows, dedupe_fields in specs:
        _FileIngestor(
            conn,
            source_file,
            source_paths[source_file],
            prepare_row=prepare_row,
            insert_rows=insert_rows,
            dedupe_fields=dedupe_fields,
            hmac_key=hmac_key,
            known_patients=known_patients,
            counters=counters,
            shift_dates=shift_dates,
        ).run()


def _verify_schema_has_no_phi(conn: DuckDBPyConnection) -> None:
    columns = [
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'main'"
        ).fetchall()
    ]
    if scan_for_phi(columns):
        raise ValidationError("schema contains forbidden identifier columns")


def _temp_path(target: Path) -> Path:
    return target.with_name(target.name + ".tmp")


def _remove_db_files(path: Path) -> None:
    for candidate in (path, Path(str(path) + ".wal")):
        if candidate.exists():
            candidate.unlink()


def _close_quietly(conn: DuckDBPyConnection | None) -> None:
    if conn is None:
        return
    try:
        conn.close()
    except Exception:
        pass


def prepare_database(
    db_path: Path, schema_dir: Path, *, reset: bool = False
) -> tuple[Path, DuckDBPyConnection]:
    """Create a fresh temp DB beside the target and apply schema; never touches target."""
    target = Path(db_path)
    if target.exists() and not reset:
        raise ValidationError("database already exists; pass --reset to rebuild")
    temp = _temp_path(target)
    _remove_db_files(temp)
    try:
        temp.parent.mkdir(parents=True, exist_ok=True)
        conn = connect_write(temp)
    except Exception:
        _remove_db_files(temp)
        raise
    try:
        repo.load_schema(conn, schema_dir)
    except BaseException:
        _close_quietly(conn)
        _remove_db_files(temp)
        raise
    return temp, conn


def _finalize_database(conn: DuckDBPyConnection, temp: Path, target: Path) -> None:
    conn.execute("CHECKPOINT")
    conn.close()
    _remove_db_files(Path(str(temp) + ".wal"))
    target_wal = Path(str(target) + ".wal")
    if target_wal.exists():
        target_wal.unlink()
    os.replace(temp, target)


def run_pipeline(
    data_dir: Path,
    db_path: Path,
    hmac_key: str,
    *,
    reset: bool = False,
    schema_dir: Path | None = None,
    shift_dates: bool = False,
) -> dict[str, object]:
    """Validate, normalize, pseudonymize and atomically load all four CSVs."""
    if not isinstance(hmac_key, str) or not hmac_key.strip():
        raise ValidationError("hmac key is required")
    source_paths = _resolve_sources(Path(data_dir))
    schema_path = Path(schema_dir) if schema_dir is not None else DEFAULT_SCHEMA_DIR
    target = Path(db_path)
    with process_lock(target):
        temp_path, conn = prepare_database(target, schema_path, reset=reset)
        try:
            with transaction(conn):
                _verify_schema_has_no_phi(conn)
                counters = _IngestCounters()
                known_patients: set[str] = set()
                try:
                    _run_all_files(
                        conn,
                        source_paths,
                        hmac_key,
                        known_patients,
                        counters,
                        shift_dates=shift_dates,
                    )
                finally:
                    known_patients.clear()
                report = counters.report()
                repo.record_ingest_run(
                    conn, SOURCE_FILES, report["totals"], report["rule_counts"]
                )
                repo.create_indexes(conn)
            _finalize_database(conn, temp_path, target)
            return report
        except BaseException:
            _close_quietly(conn)
            _remove_db_files(temp_path)
            raise
