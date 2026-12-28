"""AST guard accepts safe aggregate SQL and rejects everything else."""

from __future__ import annotations

import pytest

from app.agent.sql_guard import SqlRejected, validate_sql

COUNT_EXPR = "COUNT(DISTINCT p.patient_pseudo) AS patient_count"

ALLOWED = {
    "gender_counts": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} "
        "FROM patients p GROUP BY p.gender"
    ),
    "global_count": f"SELECT {COUNT_EXPR} FROM patients p",
    "filtered_join": (
        f"SELECT c.description AS diagnosis, {COUNT_EXPR} "
        "FROM conditions c JOIN patients p ON p.patient_pseudo = c.patient_pseudo "
        "WHERE c.code = 'A' GROUP BY c.description"
    ),
    "cte_cohort": (
        "WITH cohort AS (SELECT c.patient_pseudo AS patient_pseudo FROM conditions c "
        "WHERE c.code = 'A') "
        f"SELECT p.gender AS gender, {COUNT_EXPR} "
        "FROM patients p JOIN cohort c ON c.patient_pseudo = p.patient_pseudo "
        "GROUP BY p.gender"
    ),
    "month_bucket": (
        f"SELECT date_trunc('month', o.obs_date) AS month, {COUNT_EXPR} "
        "FROM observations o JOIN patients p ON p.patient_pseudo = o.patient_pseudo "
        "GROUP BY 1"
    ),
    "age_band": (
        "SELECT CASE WHEN date_diff('year', p.birth_date, CURRENT_DATE) >= 65 "
        f"THEN '65+' ELSE '<65' END AS age_band, {COUNT_EXPR} "
        "FROM patients p GROUP BY 1"
    ),
    "avg_numeric": (
        f"SELECT p.gender AS gender, AVG(o.value_num) AS avg_value, {COUNT_EXPR} "
        "FROM observations o JOIN patients p ON p.patient_pseudo = o.patient_pseudo "
        "GROUP BY p.gender"
    ),
    "sum_numeric": (
        f"SELECT p.gender AS gender, SUM(o.value_num) AS total_value, {COUNT_EXPR} "
        "FROM observations o JOIN patients p ON p.patient_pseudo = o.patient_pseudo "
        "GROUP BY p.gender"
    ),
    "order_limit": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "GROUP BY p.gender ORDER BY patient_count DESC LIMIT 10"
    ),
    "having_other_aggregate": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "GROUP BY p.gender HAVING COUNT(*) > 0"
    ),
    "qualified_patient_pseudo_count": (
        "SELECT p.gender AS gender, count(DISTINCT p.patient_pseudo) AS patient_count "
        "FROM patients p GROUP BY p.gender"
    ),
    "and_or_filters": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "WHERE (p.gender = 'F' OR p.gender = 'M') AND p.birth_date IS NOT NULL "
        "GROUP BY p.gender"
    ),
    "cte_anti_join": (
        "WITH first_metformin AS ("
        "SELECT m.patient_pseudo AS patient_pseudo, m.start_date AS first_date "
        "FROM medications m LEFT JOIN medications earlier "
        "ON earlier.patient_pseudo = m.patient_pseudo "
        "AND earlier.is_metformin = TRUE AND earlier.start_date < m.start_date "
        "WHERE m.is_metformin = TRUE AND earlier.patient_pseudo IS NULL) "
        f"SELECT p.gender AS gender, {COUNT_EXPR} "
        "FROM patients p JOIN first_metformin f "
        "ON f.patient_pseudo = p.patient_pseudo GROUP BY p.gender"
    ),
    "avg_from_cte": (
        "WITH v AS (SELECT o.patient_pseudo AS patient_pseudo, o.value_num AS value_num "
        "FROM observations o) "
        f"SELECT p.gender AS gender, AVG(v.value_num) AS avg_value, {COUNT_EXPR} "
        "FROM patients p JOIN v ON v.patient_pseudo = p.patient_pseudo GROUP BY p.gender"
    ),
}

REJECTED = {
    "raw_rows": "SELECT p.gender AS gender FROM patients p",
    "missing_patient_count": (
        "SELECT p.gender AS gender, COUNT(*) AS n FROM patients p GROUP BY p.gender"
    ),
    "wrong_patient_count": (
        "SELECT p.gender AS gender, COUNT(*) AS patient_count FROM patients p "
        "GROUP BY p.gender"
    ),
    "patient_id_output": (
        "SELECT p.patient_pseudo AS pid, COUNT(DISTINCT p.patient_pseudo) AS patient_count "
        "FROM patients p GROUP BY p.patient_pseudo"
    ),
    "ungrouped_output": (
        f"SELECT p.gender AS gender, p.race AS race, {COUNT_EXPR} "
        "FROM patients p GROUP BY p.gender"
    ),
    "hidden_group_key": (
        f"SELECT p.race AS race, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    ),
    "hidden_group_only": (
        f"SELECT {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    ),
    "select_star": f"SELECT * , {COUNT_EXPR} FROM patients p",
    "output_missing_alias": (
        "SELECT p.gender, COUNT(DISTINCT p.patient_pseudo) AS patient_count "
        "FROM patients p GROUP BY p.gender"
    ),
    "duplicate_alias": (
        f"SELECT p.gender AS gender, p.race AS gender, {COUNT_EXPR} "
        "FROM patients p GROUP BY p.gender, p.race"
    ),
    "min_aggregate": (
        f"SELECT p.gender AS gender, MIN(o.value_num) AS low, {COUNT_EXPR} "
        "FROM observations o JOIN patients p ON p.patient_pseudo = o.patient_pseudo "
        "GROUP BY p.gender"
    ),
    "max_aggregate": (
        f"SELECT p.gender AS gender, MAX(o.value_num) AS high, {COUNT_EXPR} "
        "FROM observations o JOIN patients p ON p.patient_pseudo = o.patient_pseudo "
        "GROUP BY p.gender"
    ),
    "median_aggregate": (
        f"SELECT p.gender AS gender, MEDIAN(o.value_num) AS mid, {COUNT_EXPR} "
        "FROM observations o JOIN patients p ON p.patient_pseudo = o.patient_pseudo "
        "GROUP BY p.gender"
    ),
    "window_function": (
        f"SELECT p.gender AS gender, {COUNT_EXPR}, "
        "ROW_NUMBER() OVER () AS rn FROM patients p GROUP BY p.gender"
    ),
    "encounter_id": (
        f"SELECT c.encounter_pseudo AS encounter, {COUNT_EXPR} "
        "FROM conditions c JOIN patients p ON p.patient_pseudo = c.patient_pseudo "
        "GROUP BY c.encounter_pseudo"
    ),
    "patient_filter": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "WHERE p.patient_pseudo = 'PAT-0' GROUP BY p.gender"
    ),
    "final_patient_null_filter": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "WHERE p.patient_pseudo IS NULL GROUP BY p.gender"
    ),
    "cte_patient_filter": (
        "WITH cohort AS (SELECT c.patient_pseudo AS patient_pseudo FROM conditions c "
        "WHERE c.patient_pseudo = 'PAT-0') "
        f"SELECT p.gender AS gender, {COUNT_EXPR} "
        "FROM patients p JOIN cohort c ON c.patient_pseudo = p.patient_pseudo "
        "GROUP BY p.gender"
    ),
    "patient_join_literal": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} "
        "FROM patients p JOIN conditions c ON p.patient_pseudo = c.patient_pseudo "
        "AND c.patient_pseudo = 'PAT-0' GROUP BY p.gender"
    ),
    "patient_using": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} "
        "FROM patients p JOIN conditions c USING (patient_pseudo) GROUP BY p.gender"
    ),
    "cte_leaks_patient_id": (
        "WITH cohort AS (SELECT c.patient_pseudo AS pid FROM conditions c) "
        f"SELECT c.pid AS pid, {COUNT_EXPR} "
        "FROM patients p JOIN cohort c ON c.pid = p.patient_pseudo GROUP BY c.pid"
    ),
    "cte_aggregates_patient_id": (
        "WITH cohort AS (SELECT COUNT(DISTINCT c.patient_pseudo) AS n FROM conditions c) "
        f"SELECT c.n AS n, {COUNT_EXPR} FROM patients p JOIN cohort c ON true "
        "GROUP BY c.n"
    ),
    "cte_small_count_leak": (
        "WITH small AS (SELECT COUNT(*) AS n FROM conditions c WHERE c.code = 'B') "
        f"SELECT s.n AS condition_rows, {COUNT_EXPR} FROM patients p CROSS JOIN small s "
        "GROUP BY s.n"
    ),
    "raw_date_group": (
        f"SELECT p.birth_date AS birth, {COUNT_EXPR} FROM patients p "
        "GROUP BY p.birth_date"
    ),
    "day_bucket_group": (
        f"SELECT date_trunc('day', o.obs_date) AS day, {COUNT_EXPR} "
        "FROM observations o JOIN patients p ON p.patient_pseudo = o.patient_pseudo "
        "GROUP BY 1"
    ),
    "date_part_day": (
        f"SELECT date_part('day', o.obs_date) AS day, {COUNT_EXPR} "
        "FROM observations o JOIN patients p ON p.patient_pseudo = o.patient_pseudo "
        "GROUP BY 1"
    ),
    "cast_date_text": (
        f"SELECT CAST(p.birth_date AS VARCHAR) AS birth, {COUNT_EXPR} "
        "FROM patients p GROUP BY 1"
    ),
    "file_reader": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} "
        "FROM patients p, read_csv('secret.csv') r GROUP BY p.gender"
    ),
    "glob_table_function": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} "
        "FROM patients p, glob('/etc/*') g GROUP BY p.gender"
    ),
    "query_table_function": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} "
        "FROM query_table('patients') p GROUP BY p.gender"
    ),
    "audit_table": (
        f"SELECT q.action AS action, {COUNT_EXPR} "
        "FROM query_audit q JOIN patients p ON true GROUP BY q.action"
    ),
    "catalog_table": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} "
        "FROM duckdb_tables() t JOIN patients p ON true GROUP BY p.gender"
    ),
    "schema_qualified": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM main.patients p GROUP BY p.gender"
    ),
    "multiple_statements": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender; "
        "DROP TABLE patients"
    ),
    "delete_statement": "DELETE FROM patients",
    "insert_statement": "INSERT INTO patients (patient_pseudo) VALUES ('x')",
    "pragma_statement": "PRAGMA show_tables",
    "union": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender "
        "UNION SELECT 'x' AS gender, 1 AS patient_count FROM patients"
    ),
    "predicate_subquery": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "WHERE EXISTS (SELECT 1 FROM conditions c WHERE c.patient_pseudo = p.patient_pseudo) "
        "GROUP BY p.gender"
    ),
    "scalar_subquery_output": (
        f"SELECT (SELECT c.description FROM conditions c LIMIT 1) AS dx, {COUNT_EXPR} "
        "FROM patients p"
    ),
    "offset": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "GROUP BY p.gender LIMIT 5 OFFSET 1"
    ),
    "limit_expression": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "GROUP BY p.gender LIMIT 1 + 1"
    ),
    "sum_text": (
        f"SELECT p.gender AS gender, SUM(p.gender) AS total, {COUNT_EXPR} "
        "FROM patients p GROUP BY p.gender"
    ),
    "sum_case_filter": (
        f"SELECT p.gender AS gender, "
        "SUM(CASE WHEN p.race = 'white' THEN 1 ELSE 0 END) AS n, "
        f"{COUNT_EXPR} FROM patients p GROUP BY p.gender"
    ),
    "count_case_filter": (
        f"SELECT p.gender AS gender, "
        "COUNT(CASE WHEN p.race = 'white' THEN 1 END) AS n, "
        f"{COUNT_EXPR} FROM patients p GROUP BY p.gender"
    ),
    "count_filter_clause": (
        f"SELECT p.gender AS gender, "
        "COUNT(*) FILTER (WHERE p.race = 'white') AS n, "
        f"{COUNT_EXPR} FROM patients p GROUP BY p.gender"
    ),
    "having_patient_count_alias": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "GROUP BY p.gender HAVING patient_count > 5"
    ),
    "having_patient_count_expr": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "GROUP BY p.gender HAVING COUNT(DISTINCT p.patient_pseudo) > 5"
    ),
    "hidden_order": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "GROUP BY p.gender ORDER BY p.race"
    ),
    "rollup": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY ROLLUP(p.gender)"
    ),
    "recursive_cte": (
        "WITH RECURSIVE r AS (SELECT 1 AS n) "
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    ),
    "cte_column_list": (
        "WITH cohort(pid) AS (SELECT c.patient_pseudo FROM conditions c) "
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    ),
    "select_distinct": (
        f"SELECT DISTINCT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
    ),
    "unknown_function": (
        f"SELECT p.gender AS gender, current_setting('x') AS s, {COUNT_EXPR} "
        "FROM patients p GROUP BY p.gender, current_setting('x')"
    ),
    "order_by_patient_id": (
        f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p "
        "GROUP BY p.gender ORDER BY p.patient_pseudo"
    ),
}


@pytest.mark.parametrize("sql", ALLOWED.values(), ids=ALLOWED.keys())
def test_allowed_queries(sql: str) -> None:
    assert validate_sql(sql)


@pytest.mark.parametrize("sql", REJECTED.values(), ids=REJECTED.keys())
def test_rejected_queries(sql: str) -> None:
    with pytest.raises(SqlRejected):
        validate_sql(sql)


@pytest.mark.parametrize("sql", ["", "   ", "SELECT 1", "x" * 9000, None, 123])
def test_bad_input_rejected(sql: object) -> None:
    with pytest.raises(SqlRejected):
        validate_sql(sql)
