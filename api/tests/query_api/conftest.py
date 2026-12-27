"""Synthetic query-API fixtures built by running the real ingestion pipeline."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from app.ingestion.pipeline import run_pipeline

HMAC_KEY = "test-query-key"

PATIENTS_HEADER = [
    "Id",
    "BIRTHDATE",
    "DEATHDATE",
    "SSN",
    "DRIVERS",
    "PASSPORT",
    "PREFIX",
    "FIRST",
    "LAST",
    "SUFFIX",
    "MAIDEN",
    "MARITAL",
    "RACE",
    "ETHNICITY",
    "GENDER",
    "BIRTHPLACE",
    "ADDRESS",
    "CITY",
    "STATE",
    "COUNTY",
    "ZIP",
    "LAT",
    "LON",
    "HEALTHCARE_EXPENSES",
    "HEALTHCARE_COVERAGE",
]
CONDITIONS_HEADER = ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"]
MEDICATIONS_HEADER = [
    "START",
    "STOP",
    "PATIENT",
    "PAYER",
    "ENCOUNTER",
    "CODE",
    "DESCRIPTION",
    "BASE_COST",
    "PAYER_COVERAGE",
    "DISPENSES",
    "TOTALCOST",
    "REASONCODE",
    "REASONDESCRIPTION",
]
OBSERVATIONS_HEADER = [
    "DATE",
    "PATIENT",
    "ENCOUNTER",
    "CODE",
    "DESCRIPTION",
    "VALUE",
    "UNITS",
    "TYPE",
]


def _write_csv(root: Path, filename: str, header: list[str], rows: list[list[str]]) -> None:
    with (root / filename).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _patient_row(raw_id: str, birth: str) -> list[str]:
    return [
        raw_id,
        birth,
        "",
        "000-00-0000",
        "DL-QUERY",
        "PP-QUERY",
        "",
        "Query",
        "Patient",
        "",
        "",
        "M",
        "white",
        "nonhispanic",
        "F",
        "Query Birthplace",
        "1 Query Street",
        "Query City",
        "MA",
        "Query County",
        "00000",
        "0",
        "0",
        "0",
        "0",
    ]


def _condition_row(start: str, patient: str, code: str, description: str) -> list[str]:
    return [start, "", patient, f"QRY-ENC-{patient}", code, description]


def _medication_row(start: str, patient: str, code: str, description: str) -> list[str]:
    return [
        start,
        "",
        patient,
        "QUERY-PAYER-SECRET",
        f"QRY-ENC-{patient}",
        code,
        description,
        "0",
        "0",
        "1",
        "0",
        "",
        "",
    ]


def _observation_row(
    date: str, patient: str, code: str, description: str, value: str, unit: str
) -> list[str]:
    return [date, patient, f"QRY-ENC-{patient}", code, description, value, unit, "numeric"]


def _write_dataset(
    root: Path,
    patients: list[list[str]],
    conditions: list[list[str]],
    medications: list[list[str]],
    observations: list[list[str]],
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _write_csv(root, "patients.csv", PATIENTS_HEADER, patients)
    _write_csv(root, "conditions.csv", CONDITIONS_HEADER, conditions)
    _write_csv(root, "medications.csv", MEDICATIONS_HEADER, medications)
    _write_csv(root, "observations.csv", OBSERVATIONS_HEADER, observations)


def build_rich_dataset(root: Path) -> None:
    """20 patients: P0-P11 eligible research cohort, P12-P19 edge/small groups."""
    patients: list[list[str]] = []
    conditions: list[list[str]] = []
    medications: list[list[str]] = []
    observations: list[list[str]] = []

    for index in range(12):
        patient = f"QRY-PAT-{index:03d}"
        birth = "2006-01-15" if index == 0 else "1980-01-01"
        patients.append(_patient_row(patient, birth))
        condition_start = "2010-01-01" if index == 3 else "2024-01-10"
        conditions.append(
            _condition_row(condition_start, patient, "44054006", "Type 2 diabetes mellitus")
        )
        metformin_desc = (
            "  Metformin   HCl 500 MG " if index % 2 == 0 else "METFORMIN HCl 500 MG"
        )
        medications.append(_medication_row("2024-01-15", patient, "6809", metformin_desc))
        if index == 1:
            medications.append(
                _medication_row("2024-06-01", patient, "6809", "Metformin HCl 500 MG")
            )
        if index == 4:
            medications.append(
                _medication_row("2023-02-29", patient, "6809", "Metformin HCl 500 MG")
            )
        hba1c_date = "2024-04-01" if index == 4 else "2024-02-01"
        hba1c_value = "5.8" if index == 5 else "6.5"
        observations.append(
            _observation_row(
                hba1c_date, patient, "4548-4", "Hemoglobin A1c", hba1c_value, "%"
            )
        )
        if index == 1:
            observations.append(
                _observation_row(
                    "2024-03-01", patient, "4548-4", "Hemoglobin A1c", "7.0", "%"
                )
            )
        if index < 10:
            observations.append(
                _observation_row(
                    "2024-02-01",
                    patient,
                    "8462-4",
                    "Diastolic Blood Pressure",
                    "80",
                    "mm[Hg]",
                )
            )

    for index in (12, 13):
        patient = f"QRY-PAT-{index:03d}"
        patients.append(_patient_row(patient, "1985-05-05"))
        conditions.append(_condition_row("2024-01-10", patient, "RARE01", "Rare diagnosis"))
        medications.append(_medication_row("2024-01-15", patient, "161", "Ibuprofen 200 MG"))
        observations.append(_observation_row("2024-02-01", patient, "QALY", "QALY", "1.5", "a"))

    edge_specs = (
        (14, "2006-01-16", True, True, "2024-02-01", "6.5"),
        (15, "1980-01-01", False, True, "2024-02-01", "6.5"),
        (16, "1980-01-01", True, True, "2024-02-01", "5.7"),
        (17, "1980-01-01", True, True, "2024-01-15", "6.5"),
        (18, "1980-01-01", True, True, "2024-01-14", "6.5"),
        (19, "1980-01-01", True, False, "2024-02-01", "6.5"),
    )
    for index, birth, has_t2d, has_metformin, hba1c_date, hba1c_value in edge_specs:
        patient = f"QRY-PAT-{index:03d}"
        patients.append(_patient_row(patient, birth))
        if has_t2d:
            conditions.append(
                _condition_row("2024-01-10", patient, "44054006", "Type 2 diabetes mellitus")
            )
        if has_metformin:
            medications.append(
                _medication_row("2024-01-15", patient, "6809", "Metformin HCl 500 MG")
            )
        observations.append(
            _observation_row(
                hba1c_date, patient, "4548-4", "Hemoglobin A1c", hba1c_value, "%"
            )
        )

    _write_dataset(root, patients, conditions, medications, observations)


def build_research_dataset(root: Path, eligible_count: int) -> None:
    patients: list[list[str]] = []
    conditions: list[list[str]] = []
    medications: list[list[str]] = []
    observations: list[list[str]] = []

    for index in range(eligible_count):
        patient = f"RES-PAT-{index:03d}"
        patients.append(_patient_row(patient, "1980-01-01"))
        conditions.append(
            _condition_row("2024-01-10", patient, "44054006", "Type 2 diabetes mellitus")
        )
        medications.append(_medication_row("2024-01-15", patient, "6809", "Metformin HCl 500 MG"))
        observations.append(
            _observation_row("2024-02-01", patient, "4548-4", "Hemoglobin A1c", "6.5", "%")
        )

    if eligible_count == 0:
        patients.append(_patient_row("RES-PAT-000", "1980-01-01"))

    _write_dataset(root, patients, conditions, medications, observations)


@pytest.fixture
def rich_dataset_dir(tmp_path: Path) -> Path:
    root = tmp_path / "rich_dataset"
    build_rich_dataset(root)
    return root


@pytest.fixture
def rich_db(rich_dataset_dir: Path, tmp_path: Path) -> Path:
    db_path = tmp_path / "rich.duckdb"
    run_pipeline(rich_dataset_dir, db_path, HMAC_KEY, reset=True)
    return db_path


@pytest.fixture
def research_db_factory(tmp_path: Path):
    def make(eligible_count: int) -> Path:
        root = tmp_path / f"research_{eligible_count}"
        build_research_dataset(root, eligible_count)
        db_path = tmp_path / f"research_{eligible_count}.duckdb"
        run_pipeline(root, db_path, HMAC_KEY, reset=True)
        return db_path

    return make
