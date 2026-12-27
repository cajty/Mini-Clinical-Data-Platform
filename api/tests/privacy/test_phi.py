"""PHI allowlists, stripping, and forbidden-column scanning."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.db import connect_read_only
from app.core.errors import ValidationError
from app.privacy import phi, pseudonym

KEY = "test-only-key"


def test_allowed_columns_exact_per_source() -> None:
    assert phi.allowed_columns("patients.csv") == frozenset(
        {"Id", "BIRTHDATE", "DEATHDATE", "GENDER", "RACE", "ETHNICITY"}
    )
    assert phi.allowed_columns("conditions.csv") == frozenset(
        {"START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"}
    )
    assert phi.allowed_columns("medications.csv") == frozenset(
        {"START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"}
    )
    assert phi.allowed_columns("observations.csv") == frozenset(
        {"DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS"}
    )


def test_unknown_source_file_refused() -> None:
    with pytest.raises(ValidationError):
        phi.allowed_columns("unknown.csv")
    with pytest.raises(ValidationError):
        phi.strip_phi("unknown.csv", {}, KEY)


def test_strip_patients_keeps_only_safe_columns_and_pseudonymizes_id() -> None:
    raw = {
        "Id": "  RAW-PATIENT-0001  ",
        "BIRTHDATE": "1980-01-02",
        "DEATHDATE": "",
        "GENDER": "F",
        "RACE": "white",
        "ETHNICITY": "nonhispanic",
        "SSN": "SSN-SECRET",
        "DRIVERS": "DL-SECRET",
        "PASSPORT": "PP-SECRET",
        "PREFIX": "Mr.",
        "FIRST": "FIRST-SECRET",
        "LAST": "LAST-SECRET",
        "SUFFIX": "Jr.",
        "MAIDEN": "MAIDEN-SECRET",
        "MARITAL": "M",
        "BIRTHPLACE": "BIRTHPLACE-SECRET",
        "ADDRESS": "ADDRESS-SECRET",
        "CITY": "CITY-SECRET",
        "STATE": "STATE-SECRET",
        "COUNTY": "COUNTY-SECRET",
        "ZIP": "ZIP-SECRET",
        "LAT": "1.23",
        "LON": "4.56",
        "HEALTHCARE_EXPENSES": "100",
        "HEALTHCARE_COVERAGE": "50",
    }

    safe = phi.strip_phi("patients.csv", raw, KEY)
    dumped = json.dumps(safe, sort_keys=True)

    assert set(safe) == {
        "patient_pseudo",
        "BIRTHDATE",
        "DEATHDATE",
        "GENDER",
        "RACE",
        "ETHNICITY",
    }
    assert safe["patient_pseudo"] == pseudonym.patient_pseudo(KEY, "RAW-PATIENT-0001")
    for sentinel in (
        "RAW-PATIENT-0001",
        "SSN-SECRET",
        "FIRST-SECRET",
        "LAST-SECRET",
        "ADDRESS-SECRET",
        "CITY-SECRET",
        "ZIP-SECRET",
        "BIRTHPLACE-SECRET",
        "MAIDEN-SECRET",
        "1.23",
        "4.56",
        "100",
        "50",
    ):
        assert sentinel not in dumped


def test_strip_encounters_and_optional_blank_encounter() -> None:
    condition = {
        "START": "2020-01-02",
        "STOP": "",
        "PATIENT": "RAW-PATIENT-0002",
        "ENCOUNTER": "RAW-ENCOUNTER-0002",
        "CODE": "44054006",
        "DESCRIPTION": "Type 2 diabetes",
    }
    safe_condition = phi.strip_phi("conditions.csv", condition, KEY)
    assert set(safe_condition) == {
        "patient_pseudo",
        "encounter_pseudo",
        "START",
        "STOP",
        "CODE",
        "DESCRIPTION",
    }
    assert safe_condition["patient_pseudo"] == pseudonym.patient_pseudo(
        KEY, "RAW-PATIENT-0002"
    )
    assert safe_condition["encounter_pseudo"] == pseudonym.encounter_pseudo(
        KEY, "RAW-ENCOUNTER-0002"
    )
    assert "RAW-PATIENT-0002" not in json.dumps(safe_condition)
    assert "RAW-ENCOUNTER-0002" not in json.dumps(safe_condition)

    observation = {
        "DATE": "2020-01-03",
        "PATIENT": "RAW-PATIENT-0002",
        "ENCOUNTER": "",
        "CODE": "4548-4",
        "DESCRIPTION": "HbA1c",
        "VALUE": "6.1",
        "UNITS": "%",
        "TYPE": "numeric",
    }
    safe_obs = phi.strip_phi("observations.csv", observation, KEY)
    assert safe_obs["encounter_pseudo"] is None
    assert "TYPE" not in safe_obs
    assert "ENCOUNTER" not in safe_obs
    assert "PATIENT" not in safe_obs


def test_strip_medications_drops_payer_costs_and_optional_reason_fields() -> None:
    raw = {
        "START": "2020-01-02T03:04:05Z",
        "STOP": "",
        "PATIENT": "RAW-PATIENT-0003",
        "ENCOUNTER": "RAW-ENCOUNTER-0003",
        "CODE": "6809",
        "DESCRIPTION": "Metformin HCl 500 MG",
        "PAYER": "PAYER-SECRET",
        "BASE_COST": "12.34",
        "PAYER_COVERAGE": "5.67",
        "DISPENSES": "3",
        "TOTALCOST": "8.90",
        "REASONCODE": "",
        "REASONDESCRIPTION": "REASON-SECRET",
    }
    safe = phi.strip_phi("medications.csv", raw, KEY)
    assert set(safe) == {
        "patient_pseudo",
        "encounter_pseudo",
        "START",
        "STOP",
        "CODE",
        "DESCRIPTION",
    }
    dumped = json.dumps(safe)
    assert "PAYER-SECRET" not in dumped
    assert "REASON-SECRET" not in dumped
    assert "12.34" not in dumped
    assert "8.90" not in dumped


def test_strip_omits_absent_optional_columns() -> None:
    safe = phi.strip_phi(
        "observations.csv",
        {
            "DATE": "2020-01-02",
            "PATIENT": "RAW-PATIENT-0004",
            "CODE": "QALY",
            "DESCRIPTION": "QALY",
            "VALUE": "1",
        },
        KEY,
    )
    assert set(safe) == {"DATE", "patient_pseudo", "CODE", "DESCRIPTION", "VALUE"}


def test_scan_for_phi_flags_identifiers_and_ignores_safe_names() -> None:
    columns = [
        "patient_pseudo",
        "FIRST",
        "  ssn ",
        "ADDRESS",
        "Id",
        "id",
        "payer",
        "encounter_id",
        "encounter_pseudo",
        "drug_name",
        "source_file",
    ]
    assert phi.scan_for_phi(columns) == [
        "FIRST",
        "  ssn ",
        "ADDRESS",
        "Id",
        "payer",
        "encounter_id",
    ]
    assert phi.scan_for_phi([]) == []


def test_stored_schema_has_no_phi_columns(schema_db_path: Path) -> None:
    conn = connect_read_only(schema_db_path)
    try:
        columns = [
            row[0]
            for row in conn.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'main' ORDER BY table_name, ordinal_position"
            ).fetchall()
        ]
    finally:
        conn.close()
    assert columns
    assert phi.scan_for_phi(columns) == []
