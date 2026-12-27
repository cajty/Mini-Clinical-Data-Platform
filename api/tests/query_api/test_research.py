"""Research cohort SQL semantics, threshold refusal, and fail-closed audit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.db import connect_read_only
from app.core.errors import DatabaseUnavailableError, PrivacyRefusalError
from app.privacy import pseudonym
from app.query_api import guard, research

KEY = "test-query-key"


def _audit_rows(db_path: Path) -> list[tuple[object, ...]]:
    conn = connect_read_only(db_path)
    try:
        return conn.execute(
            "SELECT action, result, cause, details FROM query_audit ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def _details(raw: object) -> dict[str, object]:
    return json.loads(raw) if isinstance(raw, str) else dict(raw)  # type: ignore[arg-type]


def _research_members(db_path: Path) -> set[str]:
    sql = research.build_research_sql().replace(
        "SELECT COUNT(DISTINCT fm.patient_pseudo) AS patient_count",
        "SELECT DISTINCT fm.patient_pseudo AS patient_pseudo",
    )
    conn = connect_read_only(db_path)
    try:
        return {str(row[0]) for row in conn.execute(sql).fetchall()}
    finally:
        conn.close()


def test_build_research_sql_contains_locked_predicates() -> None:
    sql = research.build_research_sql()
    for fragment in (
        "is_metformin = TRUE",
        "MIN(start_date)",
        "44054006",
        "INTERVAL 18 YEAR",
        "4548-4",
        "unit = '%'",
        "value_num > 5.7",
        "obs_date > fm.first_date",
        "COUNT(DISTINCT fm.patient_pseudo)",
    ):
        assert fragment in sql


def test_research_cohort_membership_covers_edge_cases(rich_db: Path) -> None:
    expected = {
        pseudonym.patient_pseudo(KEY, f"QRY-PAT-{index:03d}") for index in range(12)
    }

    assert _research_members(rich_db) == expected
    assert research.run_research(rich_db, 10) == 12

    audit_rows = _audit_rows(rich_db)
    assert len(audit_rows) == 1
    action, result, cause, details_raw = audit_rows[0]
    assert (action, result, cause) == ("metformin_hba1c_query", "allowed", None)
    details = _details(details_raw)
    assert details == {
        "endpoint": "/api/v1/queries/metformin-hba1c",
        "min_group_size": 10,
    }
    assert "12" not in json.dumps(details)


def test_research_threshold_nine_refused_ten_allowed_zero_refused(
    research_db_factory,
) -> None:
    db9 = research_db_factory(9)
    with pytest.raises(PrivacyRefusalError) as caught9:
        research.run_research(db9, 10)
    assert caught9.value.detail == "count below minimum group size"
    assert "9" not in caught9.value.detail
    row9 = _audit_rows(db9)[0]
    assert row9[0:3] == ("metformin_hba1c_query", "denied", "k_anonymity")
    assert _details(row9[3]) == {
        "endpoint": "/api/v1/queries/metformin-hba1c",
        "min_group_size": 10,
    }

    db10 = research_db_factory(10)
    assert research.run_research(db10, 10) == 10
    assert _audit_rows(db10)[0][0:3] == (
        "metformin_hba1c_query",
        "allowed",
        None,
    )

    db0 = research_db_factory(0)
    with pytest.raises(PrivacyRefusalError) as caught0:
        research.run_research(db0, 10)
    assert "0" not in caught0.value.detail
    assert _audit_rows(db0)[0][0:3] == (
        "metformin_hba1c_query",
        "denied",
        "k_anonymity",
    )


def test_research_missing_db_does_not_create_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.duckdb"
    with pytest.raises(DatabaseUnavailableError):
        research.run_research(missing, 10)
    assert not missing.exists()


def test_research_audit_failure_blocks_answer(
    research_db_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    db10 = research_db_factory(10)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(guard, "record_query_audit", boom)
    with pytest.raises(RuntimeError):
        research.run_research(db10, 10)
