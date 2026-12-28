"""Synthetic clinical DB for agent tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.db import connect_write, load_schema

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "db" / "schema"
MIN_GROUP = 3


@pytest.fixture()
def agent_db(tmp_path: Path) -> Path:
    """Six patients, two gender groups of three, one small condition group."""
    db_path = tmp_path / "agent.duckdb"
    conn = connect_write(db_path)
    try:
        load_schema(conn, SCHEMA_DIR)
        patients = [
            ("PAT-0", "1980-01-01", "F", "white", "nh"),
            ("PAT-1", "1980-01-01", "F", "white", "nh"),
            ("PAT-2", "1980-01-01", "F", "white", "nh"),
            ("PAT-3", "1970-01-01", "M", "white", "nh"),
            ("PAT-4", "1970-01-01", "M", "white", "nh"),
            ("PAT-5", "1970-01-01", "M", "white", "nh"),
        ]
        conn.executemany(
            "INSERT INTO patients (patient_pseudo, birth_date, gender, race, ethnicity) "
            "VALUES (?, ?, ?, ?, ?)",
            patients,
        )
        conditions = [
            ("PAT-0", "E0", "2024-01-01", "A", "Condition A"),
            ("PAT-1", "E1", "2024-01-01", "A", "Condition A"),
            ("PAT-2", "E2", "2024-01-01", "A", "Condition A"),
            ("PAT-3", "E3", "2024-01-01", "A", "Condition A"),
            ("PAT-4", "E4", "2024-01-01", "B", "Condition B"),
            ("PAT-5", "E5", "2024-01-01", "B", "Condition B"),
        ]
        conn.executemany(
            "INSERT INTO conditions "
            "(patient_pseudo, encounter_pseudo, start_date, code, description) "
            "VALUES (?, ?, ?, ?, ?)",
            conditions,
        )
        for index in range(6):
            conn.execute(
                "INSERT INTO medications (patient_pseudo, encounter_pseudo, start_date, "
                "rxnorm_code, drug_name, is_metformin) VALUES (?, ?, ?, ?, ?, ?)",
                [f"PAT-{index}", f"E{index}", "2024-01-15", "6809", "metformin", True],
            )
            value = 6.0 if index < 3 else 7.0
            conn.execute(
                "INSERT INTO observations (patient_pseudo, encounter_pseudo, obs_date, "
                "loinc_code, description, value_num, unit) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [f"PAT-{index}", f"E{index}", "2024-02-01", "4548-4", "HbA1c", value, "%"],
            )
    finally:
        conn.close()
    return db_path
