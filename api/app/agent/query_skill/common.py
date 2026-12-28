"""Shared query-skill constants."""

from __future__ import annotations

BREAKDOWNS = ("none", "gender", "race", "ethnicity", "age_band")

AGE_BAND_SQL = (
    "CASE WHEN date_diff('year', p.birth_date, CURRENT_DATE) IS NULL THEN 'Unknown' "
    "WHEN date_diff('year', p.birth_date, CURRENT_DATE) < 18 THEN 'Under 18' "
    "WHEN date_diff('year', p.birth_date, CURRENT_DATE) < 40 THEN '18-39' "
    "WHEN date_diff('year', p.birth_date, CURRENT_DATE) < 65 THEN '40-64' "
    "ELSE '65+' END"
)
