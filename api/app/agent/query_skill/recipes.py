"""Deterministic aggregate SQL recipes for common clinical questions."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

BREAKDOWNS = ("none", "gender", "race", "ethnicity", "age_band")
_CODE_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
_UNIT_RE = re.compile(r"^\S{1,32}$")
_DRUG_RE = re.compile(r"^[a-z0-9][a-z0-9 .,()/+%-]{0,63}$")

_AGE_BAND_SQL = (
    "CASE WHEN date_diff('year', p.birth_date, CURRENT_DATE) IS NULL THEN 'Unknown' "
    "WHEN date_diff('year', p.birth_date, CURRENT_DATE) < 18 THEN 'Under 18' "
    "WHEN date_diff('year', p.birth_date, CURRENT_DATE) < 40 THEN '18-39' "
    "WHEN date_diff('year', p.birth_date, CURRENT_DATE) < 65 THEN '40-64' "
    "ELSE '65+' END"
)

_RECIPE_CATALOG: tuple[dict[str, object], ...] = (
    {
        "name": "patient_counts",
        "description": "Count all patients, optionally split by gender, race, ethnicity, or age band.",
        "parameters": ["breakdown_by"],
    },
    {
        "name": "condition_cohort",
        "description": "Count distinct patients with a condition code; optional demographic breakdown.",
        "parameters": ["condition_code (required)", "breakdown_by"],
    },
    {
        "name": "medication_cohort",
        "description": "Count distinct patients matching any combination of drug_name, rxnorm_code, metformin_only (ANDed).",
        "parameters": [
            "drug_name (at least one medication filter required)",
            "rxnorm_code",
            "metformin_only (true=metformin, false=non-metformin)",
            "breakdown_by",
        ],
    },
    {
        "name": "lab_cohort",
        "description": "Count distinct patients with a numeric observation for loinc_code, optional unit and inclusive min/max.",
        "parameters": [
            "loinc_code (required)",
            "unit",
            "min_value",
            "max_value",
            "breakdown_by",
        ],
    },
    {
        "name": "first_metformin_hba1c",
        "description": (
            "Locked research cohort: age 18+ at first metformin, type 2 diabetes "
            "(44054006), HbA1c (4548-4) > 5.7% strictly after first metformin."
        ),
        "parameters": ["breakdown_by"],
    },
)


class RecipeError(ValueError):
    """Invalid recipe name or parameters; message is safe for the model."""


@dataclass(frozen=True)
class CompiledRecipe:
    """Validated recipe output ready for the guarded SQL runner."""

    name: str
    sql: str


def recipe_catalog() -> list[dict[str, object]]:
    """Return JSON-safe recipe metadata for the query skill."""
    return [
        {
            "name": item["name"],
            "description": item["description"],
            "parameters": list(item["parameters"]),  # type: ignore[arg-type]
            "breakdown_by": list(BREAKDOWNS),
        }
        for item in _RECIPE_CATALOG
    ]


def _breakdown(value: str | None) -> str:
    text = (value or "none").strip().lower()
    if text not in BREAKDOWNS:
        raise RecipeError("breakdown_by must be one of: " + ", ".join(BREAKDOWNS))
    return text


def _select_parts(breakdown: str) -> tuple[list[str], str]:
    if breakdown == "none":
        return [], ""
    if breakdown in {"gender", "race", "ethnicity"}:
        return [f"p.{breakdown} AS {breakdown}"], "GROUP BY 1"
    return [f"{_AGE_BAND_SQL} AS age_band"], "GROUP BY 1"


def _assemble(
    breakdown: str,
    from_sql: str,
    filters: list[str],
    *,
    prefix: str = "",
) -> str:
    select_parts, group_sql = _select_parts(breakdown)
    select_parts.append("COUNT(DISTINCT p.patient_pseudo) AS patient_count")
    sql = f"{prefix}SELECT " + ", ".join(select_parts) + f" {from_sql}"
    if filters:
        sql += " WHERE " + " AND ".join(filters)
    if group_sql:
        sql += f" {group_sql}"
    return sql


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _code(label: str, value: str | None) -> str:
    text = (value or "").strip()
    if _CODE_RE.fullmatch(text) is None:
        raise RecipeError(f"{label} must be 1-32 chars: letters, digits, . _ -")
    return text


def _unit(value: str | None) -> str:
    text = (value or "").strip()
    if _UNIT_RE.fullmatch(text) is None:
        raise RecipeError("unit must be a non-empty value up to 32 chars without spaces")
    return text


def _drug(value: str | None) -> str:
    text = " ".join((value or "").lower().split())
    if _DRUG_RE.fullmatch(text) is None:
        raise RecipeError("drug_name is not a valid normalized drug name")
    return text


def _number(label: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RecipeError(f"{label} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise RecipeError(f"{label} must be a finite number")
    return number


def _number_literal(value: float) -> str:
    return str(int(value)) if value.is_integer() else repr(value)


def _reject_unused(recipe: str, **params: object) -> None:
    used = sorted(name for name, value in params.items() if value is not None)
    if used:
        raise RecipeError(f"{recipe} does not accept: {', '.join(used)}")


def _compile_patient_counts(breakdown: str, **other: object) -> str:
    _reject_unused("patient_counts", **other)
    return _assemble(breakdown, "FROM patients p", [])


def _compile_condition(
    breakdown: str,
    condition_code: str | None,
    **other: object,
) -> str:
    _reject_unused("condition_cohort", **other)
    code = _code("condition_code", condition_code)
    from_sql = (
        "FROM conditions c JOIN patients p ON p.patient_pseudo = c.patient_pseudo"
    )
    return _assemble(breakdown, from_sql, [f"c.code = {_quote(code)}"])


def _medication_filters(
    drug_name: str | None,
    rxnorm_code: str | None,
    metformin_only: bool | None,
) -> list[str]:
    filters: list[str] = []
    if drug_name is not None:
        filters.append(f"m.drug_name = {_quote(_drug(drug_name))}")
    if rxnorm_code is not None:
        filters.append(f"m.rxnorm_code = {_quote(_code('rxnorm_code', rxnorm_code))}")
    if metformin_only is not None:
        if not isinstance(metformin_only, bool):
            raise RecipeError("metformin_only must be true or false")
        filters.append("m.is_metformin = TRUE" if metformin_only else "m.is_metformin = FALSE")
    if not filters:
        raise RecipeError(
            "medication_cohort needs at least one of drug_name, rxnorm_code, metformin_only"
        )
    return filters


def _compile_medication(
    breakdown: str,
    drug_name: str | None,
    rxnorm_code: str | None,
    metformin_only: bool | None,
    **other: object,
) -> str:
    _reject_unused("medication_cohort", **other)
    filters = _medication_filters(drug_name, rxnorm_code, metformin_only)
    from_sql = (
        "FROM medications m JOIN patients p ON p.patient_pseudo = m.patient_pseudo"
    )
    return _assemble(breakdown, from_sql, filters)


def _lab_filters(
    loinc_code: str | None,
    unit: str | None,
    min_value: object,
    max_value: object,
) -> list[str]:
    code = _code("loinc_code", loinc_code)
    filters = [f"o.loinc_code = {_quote(code)}", "o.value_num IS NOT NULL"]
    if unit is not None:
        filters.append(f"o.unit = {_quote(_unit(unit))}")
    low = _number("min_value", min_value) if min_value is not None else None
    high = _number("max_value", max_value) if max_value is not None else None
    if low is not None and high is not None and low > high:
        raise RecipeError("min_value must not exceed max_value")
    if low is not None:
        filters.append(f"o.value_num >= {_number_literal(low)}")
    if high is not None:
        filters.append(f"o.value_num <= {_number_literal(high)}")
    return filters


def _compile_lab(
    breakdown: str,
    loinc_code: str | None,
    unit: str | None,
    min_value: object,
    max_value: object,
    **other: object,
) -> str:
    _reject_unused("lab_cohort", **other)
    filters = _lab_filters(loinc_code, unit, min_value, max_value)
    from_sql = (
        "FROM observations o JOIN patients p ON p.patient_pseudo = o.patient_pseudo"
    )
    return _assemble(breakdown, from_sql, filters)


_RESEARCH_CTE = """WITH first_metformin AS (
  SELECT m.patient_pseudo AS patient_pseudo, m.start_date AS first_date
  FROM medications m
  LEFT JOIN medications earlier
    ON earlier.patient_pseudo = m.patient_pseudo
   AND earlier.is_metformin = TRUE
   AND earlier.start_date < m.start_date
  WHERE m.is_metformin = TRUE
    AND earlier.patient_pseudo IS NULL
),
type2 AS (
  SELECT c.patient_pseudo AS patient_pseudo
  FROM conditions c
  WHERE c.code = '44054006'
),
a1c AS (
  SELECT o.patient_pseudo AS patient_pseudo, o.obs_date AS obs_date
  FROM observations o
  WHERE o.loinc_code = '4548-4' AND o.unit = '%'
    AND o.value_num IS NOT NULL AND o.value_num > 5.7
)
"""


def _compile_research(breakdown: str, **other: object) -> str:
    _reject_unused("first_metformin_hba1c", **other)
    from_sql = (
        "FROM first_metformin f "
        "JOIN patients p ON p.patient_pseudo = f.patient_pseudo "
        "JOIN type2 t ON t.patient_pseudo = p.patient_pseudo "
        "JOIN a1c a ON a.patient_pseudo = p.patient_pseudo AND a.obs_date > f.first_date"
    )
    return _assemble(
        breakdown,
        from_sql,
        ["p.birth_date <= CAST(f.first_date - INTERVAL 18 YEAR AS DATE)"],
        prefix=_RESEARCH_CTE,
    )


def compile_recipe(
    recipe: str,
    *,
    breakdown_by: str = "none",
    condition_code: str | None = None,
    drug_name: str | None = None,
    rxnorm_code: str | None = None,
    metformin_only: bool | None = None,
    loinc_code: str | None = None,
    unit: str | None = None,
    min_value: object = None,
    max_value: object = None,
) -> CompiledRecipe:
    """Compile one named recipe to guarded aggregate SQL."""
    name = (recipe or "").strip().lower()
    breakdown = _breakdown(breakdown_by)
    if name == "patient_counts":
        sql = _compile_patient_counts(
            breakdown,
            condition_code=condition_code, drug_name=drug_name, rxnorm_code=rxnorm_code,
            metformin_only=metformin_only, loinc_code=loinc_code, unit=unit,
            min_value=min_value, max_value=max_value,
        )
    elif name == "condition_cohort":
        sql = _compile_condition(
            breakdown, condition_code, drug_name=drug_name, rxnorm_code=rxnorm_code,
            metformin_only=metformin_only, loinc_code=loinc_code, unit=unit,
            min_value=min_value, max_value=max_value,
        )
    elif name == "medication_cohort":
        sql = _compile_medication(
            breakdown, drug_name, rxnorm_code, metformin_only,
            condition_code=condition_code, loinc_code=loinc_code, unit=unit,
            min_value=min_value, max_value=max_value,
        )
    elif name == "lab_cohort":
        sql = _compile_lab(
            breakdown, loinc_code, unit, min_value, max_value,
            condition_code=condition_code, drug_name=drug_name,
            rxnorm_code=rxnorm_code, metformin_only=metformin_only,
        )
    elif name == "first_metformin_hba1c":
        sql = _compile_research(
            breakdown,
            condition_code=condition_code, drug_name=drug_name, rxnorm_code=rxnorm_code,
            metformin_only=metformin_only, loinc_code=loinc_code, unit=unit,
            min_value=min_value, max_value=max_value,
        )
    else:
        raise RecipeError(
            "unknown recipe; use one of: " + ", ".join(item["name"] for item in _RECIPE_CATALOG)
        )
    return CompiledRecipe(name=name, sql=sql)
