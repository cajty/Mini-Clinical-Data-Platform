"""Locked metformin/HbA1c research cohort query and privacy-guarded execution."""

from __future__ import annotations

from pathlib import Path

from app.query_api.guard import guard_counts
from app.query_api.repo import fetch_count

ENDPOINT = "/api/v1/queries/metformin-hba1c"
ACTION = "metformin_hba1c_query"

_RESEARCH_SQL = """
WITH first_metformin AS (
    SELECT patient_pseudo, MIN(start_date) AS first_date
    FROM medications
    WHERE is_metformin = TRUE
    GROUP BY patient_pseudo
),
type2 AS (
    SELECT DISTINCT patient_pseudo
    FROM conditions
    WHERE code = '44054006'
)
SELECT COUNT(DISTINCT fm.patient_pseudo) AS patient_count
FROM first_metformin AS fm
JOIN patients AS p ON p.patient_pseudo = fm.patient_pseudo
JOIN type2 AS t2 ON t2.patient_pseudo = fm.patient_pseudo
WHERE p.birth_date <= CAST(fm.first_date - INTERVAL 18 YEAR AS DATE)
  AND EXISTS (
      SELECT 1
      FROM observations AS o
      WHERE o.patient_pseudo = fm.patient_pseudo
        AND o.loinc_code = '4548-4'
        AND o.unit = '%'
        AND o.value_num IS NOT NULL
        AND o.value_num > 5.7
        AND o.obs_date > fm.first_date
  )
"""


def build_research_sql() -> str:
    """Return the locked research cohort count SQL."""
    return _RESEARCH_SQL


def run_research(db_path: Path, min_group_size: int) -> int:
    """Run research count; refuse/audit below the minimum; audit before returning."""
    details = {"endpoint": ENDPOINT, "min_group_size": min_group_size}
    count = fetch_count(db_path, build_research_sql())
    guard_counts(db_path, ACTION, [count], min_group_size, details)
    return count
