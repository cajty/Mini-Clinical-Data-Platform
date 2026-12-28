"""Query skill and deterministic recipes stay valid, safe, and k-checked."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.query_skill import RecipeError, compile_recipe, recipe_catalog
from app.agent.query_skill.skill import EXAMPLES, get_query_skill, render_skill_brief
from app.agent.sql_guard import SqlRejected, validate_sql
from app.agent.sql_runner import run_sql_query
from app.core.db import connect_write, load_schema

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "db" / "schema"

COMPILED = (
    ("patient_counts", {}, "COUNT(DISTINCT"),
    ("patient_counts", {"breakdown_by": "gender"}, "p.gender"),
    ("patient_counts", {"breakdown_by": "age_band"}, "age_band"),
    ("condition_cohort", {"condition_code": "44054006", "breakdown_by": "gender"}, "c.code"),
    ("medication_cohort", {"drug_name": "metformin"}, "m.drug_name"),
    ("medication_cohort", {"rxnorm_code": "6809"}, "m.rxnorm_code"),
    ("medication_cohort", {"metformin_only": True, "breakdown_by": "age_band"}, "m.is_metformin"),
    (
        "lab_cohort",
        {"loinc_code": "4548-4", "unit": "%", "min_value": 5.7, "max_value": 10},
        "o.value_num",
    ),
    ("first_metformin_hba1c", {}, "WITH first_metformin"),
    ("first_metformin_hba1c", {"breakdown_by": "gender"}, "44054006"),
)


@pytest.mark.parametrize(("name", "params", "needle"), COMPILED)
def test_compiled_recipes_pass_guard(
    name: str, params: dict[str, object], needle: str
) -> None:
    compiled = compile_recipe(name, **params)  # type: ignore[arg-type]
    assert needle in compiled.sql
    assert validate_sql(compiled.sql)


@pytest.mark.parametrize(
    ("name", "params"),
    [
        ("nope", {}),
        ("patient_counts", {"breakdown_by": "patient_pseudo"}),
        ("patient_counts", {"condition_code": "44054006"}),
        ("condition_cohort", {}),
        ("condition_cohort", {"condition_code": "x' OR 1=1"}),
        ("medication_cohort", {}),
        ("medication_cohort", {"drug_name": "x'; DROP TABLE patients; --"}),
        ("medication_cohort", {"metformin_only": "yes"}),
        ("lab_cohort", {}),
        ("lab_cohort", {"loinc_code": "4548-4", "min_value": 10, "max_value": 1}),
        ("lab_cohort", {"loinc_code": "4548-4", "min_value": "high"}),
        ("first_metformin_hba1c", {"condition_code": "44054006"}),
    ],
)
def test_invalid_recipe_requests_rejected(name: str, params: dict[str, object]) -> None:
    with pytest.raises(RecipeError):
        compile_recipe(name, **params)  # type: ignore[arg-type]


def test_recipes_execute_with_k_checks_on_agent_db(agent_db: Path) -> None:
    allowed = {
        ("patient_counts", "none"): [{"patient_count": 6}],
        ("patient_counts", "gender"): [
            {"gender": "F", "patient_count": 3},
            {"gender": "M", "patient_count": 3},
        ],
        ("patient_counts", "age_band"): [
            {"age_band": "40-64", "patient_count": 6},
        ],
    }
    for (name, breakdown), expected in allowed.items():
        compiled = compile_recipe(name, breakdown_by=breakdown)
        assert run_sql_query(agent_db, compiled.sql, 3).rows == expected

    condition = compile_recipe(
        "condition_cohort", condition_code="A", breakdown_by="none"
    )
    assert run_sql_query(agent_db, condition.sql, 3).rows == [{"patient_count": 4}]

    medication = compile_recipe("medication_cohort", metformin_only=True)
    assert run_sql_query(agent_db, medication.sql, 3).rows == [{"patient_count": 6}]

    lab = compile_recipe(
        "lab_cohort", loinc_code="4548-4", unit="%", min_value=5.7
    )
    assert run_sql_query(agent_db, lab.sql, 3).rows == [{"patient_count": 6}]


def test_recipe_small_group_is_refused(agent_db: Path) -> None:
    compiled = compile_recipe("condition_cohort", condition_code="B")
    with pytest.raises(SqlRejected) as info:
        run_sql_query(agent_db, compiled.sql, 3)
    assert info.value.code == "privacy_refusal"


def _matching_cohort_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "cohort.duckdb"
    conn = connect_write(db_path)
    try:
        load_schema(conn, SCHEMA_DIR)
        for index in range(10):
            patient = f"PAT-{index}"
            conn.execute(
                "INSERT INTO patients (patient_pseudo, birth_date, gender, race, ethnicity) "
                "VALUES (?, '1980-01-01', 'F', 'white', 'nh')",
                [patient],
            )
            conn.execute(
                "INSERT INTO conditions (patient_pseudo, encounter_pseudo, start_date, "
                "code, description) VALUES (?, ?, '2024-01-10', '44054006', 'T2D')",
                [patient, f"E{index}"],
            )
            conn.execute(
                "INSERT INTO medications (patient_pseudo, encounter_pseudo, start_date, "
                "rxnorm_code, drug_name, is_metformin) VALUES (?, ?, '2024-01-15', "
                "'6809', 'metformin', TRUE)",
                [patient, f"E{index}"],
            )
            conn.execute(
                "INSERT INTO observations (patient_pseudo, encounter_pseudo, obs_date, "
                "loinc_code, description, value_num, unit) VALUES (?, ?, '2024-02-01', "
                "'4548-4', 'HbA1c', 6.5, '%')",
                [patient, f"E{index}"],
            )
    finally:
        conn.close()
    return db_path


def test_first_metformin_recipe_matches_cohort(tmp_path: Path) -> None:
    db_path = _matching_cohort_db(tmp_path)
    compiled = compile_recipe("first_metformin_hba1c")
    assert run_sql_query(db_path, compiled.sql, 5).rows == [{"patient_count": 10}]

    by_gender = compile_recipe("first_metformin_hba1c", breakdown_by="gender")
    assert run_sql_query(db_path, by_gender.sql, 5).rows == [
        {"gender": "F", "patient_count": 10}
    ]


def test_skill_sections_and_examples() -> None:
    everything = get_query_skill("all")
    assert {"purpose", "schema", "rules", "recipes", "examples"} <= set(everything)
    assert get_query_skill("recipes")["topic"] == "recipes"
    assert {item["name"] for item in recipe_catalog()} == {
        "patient_counts",
        "condition_cohort",
        "medication_cohort",
        "lab_cohort",
        "first_metformin_hba1c",
    }
    with pytest.raises(ValueError):
        get_query_skill("unknown")

    for example in EXAMPLES:
        assert validate_sql(example["sql"])

    brief = render_skill_brief()
    assert "run_query_recipe" in brief
    assert "first_metformin_hba1c" in brief
    assert "get_query_skill" in brief
