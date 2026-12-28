"""Structured query skill: table catalog, rules, recipes, and verified examples."""

from __future__ import annotations

from app.agent.query_skill.common import AGE_BAND_SQL, BREAKDOWNS
from app.agent.query_skill.recipes import recipe_catalog
from app.agent.query_skill.structured import aggregate_guide

PURPOSE = (
    "Schema, SQL contract, deterministic recipes, and verified example queries "
    "for answering questions from the clinical DuckDB database."
)

TABLES: dict[str, dict[str, object]] = {
    "patients": {
        "columns": {
            "patient_pseudo": "TEXT identifier; only for patient_count, cohort joins, and CTE anti-joins",
            "birth_date": "DATE; filter or derive age/date bucket, never raw output/group",
            "death_date": "DATE; filter or derive dated bucket, never raw output/group",
            "gender": "TEXT; groupable",
            "race": "TEXT; groupable",
            "ethnicity": "TEXT; groupable",
        },
        "relations": "one row per patient",
    },
    "conditions": {
        "columns": {
            "patient_pseudo": "TEXT identifier; joins/count only",
            "encounter_pseudo": "TEXT; never usable",
            "start_date": "DATE; filter or coarse bucket only",
            "stop_date": "DATE; filter or coarse bucket only",
            "code": "TEXT diagnosis code; filterable/groupable",
            "description": "TEXT diagnosis label; filterable/groupable",
        },
        "relations": "many rows per patient; join patients on patient_pseudo",
    },
    "medications": {
        "columns": {
            "patient_pseudo": "TEXT identifier; joins/count only",
            "encounter_pseudo": "TEXT; never usable",
            "start_date": "DATE; filter or coarse bucket only",
            "stop_date": "DATE; filter or coarse bucket only",
            "rxnorm_code": "TEXT; filterable/groupable",
            "drug_name": "TEXT normalized lowercase; filterable/groupable",
            "is_metformin": "BOOLEAN numeric; filterable/SUM/AVG",
        },
        "relations": "many rows per patient; join patients on patient_pseudo",
    },
    "observations": {
        "columns": {
            "patient_pseudo": "TEXT identifier; joins/count only",
            "encounter_pseudo": "TEXT; never usable",
            "obs_date": "DATE; filter or coarse bucket only",
            "loinc_code": "TEXT; filterable/groupable",
            "description": "TEXT lab label; filterable/groupable",
            "value_num": "DOUBLE numeric; filterable/SUM/AVG",
            "value_text": "TEXT; filterable/groupable",
            "unit": "TEXT canonical unit; filterable/groupable",
        },
        "relations": "many rows per patient; join patients on patient_pseudo",
    },
}

RULES: tuple[str, ...] = (
    "Send exactly one read-only SELECT. Only patients, conditions, medications, observations and CTE names are allowed tables.",
    "Every SELECT item needs a unique explicit alias, including inside CTEs and derived tables. Every JOIN needs ON.",
    "The final SELECT must include COUNT(DISTINCT p.patient_pseudo) AS patient_count over a real top-level patients alias.",
    "Every non-aggregate final output must be grouped with the same expression or its 1-based GROUP BY position.",
    "Allowed aggregates: COUNT(*), COUNT(expr), COUNT(DISTINCT non-identifier expr), SUM(numeric), AVG(numeric).",
    "Aggregate arguments cannot contain CASE, IF, or FILTER. Put cohort conditions in WHERE/JOIN so patient_count is checked.",
    "No MIN, MAX, median, quantiles, window functions, SELECT *, DISTINCT, UNION, OFFSET, or predicate/scalar subqueries.",
    "CTEs and derived tables cannot contain aggregates. Use them for cohorts, joins, anti-joins, and filters only.",
    "patient_pseudo may be a raw CTE projection and used in patient_pseudo = patient_pseudo joins or IS NULL anti-joins inside CTEs. It cannot be filtered by literal, grouped, returned, or aggregated in CTEs. encounter_pseudo is never usable.",
    "Never output or group raw dates or pseudonyms. Date filters are allowed; date output/grouping uses at most year/quarter/month buckets via YEAR, QUARTER, MONTH, date_trunc, date_part, extract, or date_diff.",
    "HAVING may repeat grouped/aggregate expressions but cannot use output aliases or the patient count. ORDER BY uses output aliases/positions; LIMIT is a non-negative integer.",
    "No schema prefixes, table functions, file/network functions, DDL/DML, PRAGMA, ATTACH, COPY, or extension calls.",
    "A privacy refusal means the value is not reportable: it may be zero or below the minimum group size. Do not assert patients exist, call the group too small as a fact, or guess a number; broaden the aggregate or state that it is not reportable.",
)

EXAMPLES: tuple[dict[str, str], ...] = (
    {
        "question": "How many patients are in the database?",
        "sql": (
            "SELECT COUNT(DISTINCT p.patient_pseudo) AS patient_count "
            "FROM patients p"
        ),
    },
    {
        "question": "How many patients have type 2 diabetes by gender?",
        "sql": (
            "WITH cohort AS (\n"
            "  SELECT c.patient_pseudo AS patient_pseudo\n"
            "  FROM conditions c\n"
            "  WHERE c.code = '44054006'\n"
            ")\n"
            "SELECT p.gender AS gender, COUNT(DISTINCT p.patient_pseudo) AS patient_count\n"
            "FROM patients p\n"
            "JOIN cohort c ON c.patient_pseudo = p.patient_pseudo\n"
            "GROUP BY p.gender"
        ),
    },
    {
        "question": "What is average HbA1c by gender?",
        "sql": (
            "SELECT p.gender AS gender, AVG(o.value_num) AS avg_hba1c, "
            "COUNT(DISTINCT p.patient_pseudo) AS patient_count\n"
            "FROM observations o\n"
            "JOIN patients p ON p.patient_pseudo = o.patient_pseudo\n"
            "WHERE o.loinc_code = '4548-4' AND o.unit = '%'\n"
            "GROUP BY p.gender"
        ),
    },
    {
        "question": "How many patients had an HbA1c test each month?",
        "sql": (
            "SELECT date_trunc('month', o.obs_date) AS month, "
            "COUNT(DISTINCT p.patient_pseudo) AS patient_count\n"
            "FROM observations o\n"
            "JOIN patients p ON p.patient_pseudo = o.patient_pseudo\n"
            "WHERE o.loinc_code = '4548-4'\n"
            "GROUP BY 1\n"
            "ORDER BY month"
        ),
    },
    {
        "question": "How many patients fall in each age band?",
        "sql": (
            "SELECT CASE "
            "WHEN date_diff('year', p.birth_date, CURRENT_DATE) IS NULL THEN 'Unknown' "
            "WHEN date_diff('year', p.birth_date, CURRENT_DATE) < 18 THEN 'Under 18' "
            "WHEN date_diff('year', p.birth_date, CURRENT_DATE) < 40 THEN '18-39' "
            "WHEN date_diff('year', p.birth_date, CURRENT_DATE) < 65 THEN '40-64' "
            "ELSE '65+' END AS age_band, "
            "COUNT(DISTINCT p.patient_pseudo) AS patient_count\n"
            "FROM patients p\n"
            "GROUP BY 1"
        ),
    },
)


def _sections() -> dict[str, object]:
    return {
        "schema": {"tables": TABLES, "breakdowns": list(BREAKDOWNS)},
        "rules": list(RULES),
        "recipes": recipe_catalog(),
        "structured_aggregate": aggregate_guide(),
        "examples": list(EXAMPLES),
    }


def get_query_skill(topic: str = "all") -> dict[str, object]:
    """Return all or one query-skill section."""
    sections = _sections()
    key = (topic or "all").strip().lower()
    if key == "all":
        return {"purpose": PURPOSE, **sections}
    if key not in sections:
        raise ValueError(
            "topic must be one of: all, schema, rules, recipes, structured_aggregate, examples"
        )
    return {"topic": key, "content": sections[key]}


def render_skill_brief() -> str:
    """Short prompt block telling the agent which skill tools to use."""
    names = ", ".join(item["name"] for item in recipe_catalog())
    topics = ", ".join(
        ["all", "schema", "rules", "recipes", "structured_aggregate", "examples"]
    )
    return (
        "Query tools, in default order:\n"
        "- run_query_recipe: deterministic aggregate recipes for matching common cohorts. "
        "Recipes: "
        + names
        + ". Breakdowns: "
        + ", ".join(BREAKDOWNS)
        + ".\n"
        "- query_aggregate(spec): DEFAULT for normal count/average/sum questions, filters, "
        "demographic or fact breakdowns, date buckets, and limits. It takes a structured "
        "QueryAggregateSpec; never hand-write SQL for a question it can express.\n"
        "- query_clinical_data(sql): guarded raw SQL fallback only when recipes and "
        "query_aggregate cannot express the question (for example OR logic, custom joins, "
        "or anti-joins).\n"
        "- get_query_skill(topic): full table catalog, SQL rules, recipes, structured "
        "aggregate field reference, and verified examples. Topics: "
        + topics
        + "."
    )
