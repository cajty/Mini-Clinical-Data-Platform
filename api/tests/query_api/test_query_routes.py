"""HTTP routes: aggregate, research, ingest report, safe errors, lock, refusal."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.db import connect_read_only
from app.core.errors import DatabaseUnavailableError
from app.main import create_app
from app.query_api import router as query_router

KEY = "test-query-key"


def _client(
    db_path: Path, min_group_size: int = 10, rate_limit_per_minute: int = 60
) -> TestClient:
    app = create_app(
        Settings(
            db_path=db_path,
            hmac_key=KEY,
            min_group_size=min_group_size,
            rate_limit_per_minute=rate_limit_per_minute,
        )
    )
    return TestClient(app)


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


def test_route_handlers_are_sync_and_openapi_has_no_identifier_params(
    rich_db: Path,
) -> None:
    assert inspect.iscoroutinefunction(query_router.aggregate_query) is False
    assert inspect.iscoroutinefunction(query_router.research_metformin_hba1c) is False
    assert inspect.iscoroutinefunction(query_router.ingest_report) is False
    assert inspect.iscoroutinefunction(query_router.quality_report) is False

    with _client(rich_db) as client:
        health = client.get("/health")
        schema = client.get("/openapi.json")

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    assert {
        "/api/v1/queries/aggregate",
        "/api/v1/queries/metformin-hba1c",
        "/api/v1/ingest/report",
        "/api/v1/quality/report",
    } <= set(paths)
    schema_text = json.dumps(schema.json())
    assert "patient_pseudo" not in schema_text
    assert "patient_id" not in schema_text
    assert "encounter_pseudo" not in schema_text


def test_aggregate_route_allowed(rich_db: Path) -> None:
    with _client(rich_db) as client:
        response = client.post(
            "/api/v1/queries/aggregate",
            json={"group_by": "diagnosis", "filters": {"code": "44054006"}},
        )

    assert response.status_code == 200
    assert response.json() == {
        "group_by": "diagnosis",
        "rows": [
            {
                "key": "44054006",
                "label": "Type 2 diabetes mellitus",
                "patient_count": 17,
            }
        ],
    }
    assert set(response.json()["rows"][0]) == {"key", "label", "patient_count"}
    row = _audit_rows(rich_db)[0]
    assert row[0:3] == ("aggregate_query", "allowed", None)
    assert _details(row[3]) == {
        "endpoint": "/api/v1/queries/aggregate",
        "group_by": "diagnosis",
        "filter_keys": ["code"],
        "min_group_size": 10,
    }


def test_aggregate_route_refusal_has_no_partial_rows_or_numbers(rich_db: Path) -> None:
    with _client(rich_db) as client:
        response = client.post(
            "/api/v1/queries/aggregate", json={"group_by": "lab", "filters": {}}
        )

    assert response.status_code == 403
    body = response.json()
    assert body == {
        "error": "privacy_refusal",
        "reason": "count below minimum group size",
    }
    assert set(body) == {"error", "reason"}
    assert "rows" not in body
    assert "patient_count" not in body
    assert "10" not in json.dumps(body)
    row = _audit_rows(rich_db)[0]
    assert row[0:3] == ("aggregate_query", "denied", "k_anonymity")
    details = _details(row[3])
    assert details["group_by"] == "lab"
    assert details["filter_keys"] == []
    assert "QALY" not in json.dumps(details)


def test_aggregate_route_validation_denials_are_safe_and_audited(
    rich_db: Path,
) -> None:
    raw = "RAW-SECRET' OR 1=1"
    with _client(rich_db) as client:
        bad_group = client.post(
            "/api/v1/queries/aggregate", json={"group_by": "patients", "filters": {}}
        )
        bad_filter = client.post(
            "/api/v1/queries/aggregate",
            json={"group_by": "diagnosis", "filters": {"code": raw}},
        )

    assert bad_group.status_code == 422
    assert bad_group.json() == {"detail": "unsupported group_by", "cause": "validation"}
    assert bad_filter.status_code == 422
    assert bad_filter.json() == {"detail": "invalid filter value", "cause": "validation"}
    assert raw not in bad_filter.text

    rows = _audit_rows(rich_db)
    assert len(rows) == 2
    assert all(row[0:3] == ("aggregate_query", "denied", "validation") for row in rows)
    for row in rows:
        details = _details(row[3])
        assert details == {
            "endpoint": "/api/v1/queries/aggregate",
            "min_group_size": 10,
        }
        assert raw not in json.dumps(details)
        assert "patients" not in json.dumps(details)


def test_aggregate_route_pydantic_error_does_not_echo_input(rich_db: Path) -> None:
    sentinel = "RAW-SECRET-INPUT"
    with _client(rich_db) as client:
        response = client.post(
            "/api/v1/queries/aggregate",
            json={
                "group_by": "diagnosis",
                "filters": {},
                "raw_sql": f"SELECT * FROM patients -- {sentinel}",
            },
        )

    assert response.status_code == 422
    assert response.json() == {"detail": "invalid request", "cause": "validation"}
    assert sentinel not in response.text
    assert _audit_rows(rich_db) == []


def test_research_route_allowed_and_refused(
    rich_db: Path, research_db_factory
) -> None:
    with _client(rich_db) as client:
        allowed = client.get("/api/v1/queries/metformin-hba1c")
    assert allowed.status_code == 200
    assert allowed.json() == {"count": 12}
    row = _audit_rows(rich_db)[0]
    assert row[0:3] == ("metformin_hba1c_query", "allowed", None)
    assert _details(row[3]) == {
        "endpoint": "/api/v1/queries/metformin-hba1c",
        "min_group_size": 10,
    }

    db9 = research_db_factory(9)
    with _client(db9) as client:
        refused = client.get("/api/v1/queries/metformin-hba1c")
    assert refused.status_code == 403
    assert refused.json() == {
        "error": "privacy_refusal",
        "reason": "count below minimum group size",
    }
    assert "9" not in refused.text
    assert "10" not in refused.text
    row9 = _audit_rows(db9)[0]
    assert row9[0:3] == ("metformin_hba1c_query", "denied", "k_anonymity")
    assert "9" not in json.dumps(_details(row9[3]))

    db10 = research_db_factory(10)
    with _client(db10) as client:
        boundary = client.get("/api/v1/queries/metformin-hba1c")
    assert boundary.status_code == 200
    assert boundary.json() == {"count": 10}


def test_research_route_uses_configured_min_group_size(rich_db: Path) -> None:
    with _client(rich_db, min_group_size=13) as client:
        response = client.get("/api/v1/queries/metformin-hba1c")

    assert response.status_code == 403
    assert response.json() == {
        "error": "privacy_refusal",
        "reason": "count below minimum group size",
    }
    row = _audit_rows(rich_db)[0]
    assert row[0:3] == ("metformin_hba1c_query", "denied", "k_anonymity")
    assert _details(row[3])["min_group_size"] == 13


def test_ingest_report_route_counts_only(rich_db: Path) -> None:
    with _client(rich_db) as client:
        response = client.get("/api/v1/ingest/report")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"last_ingest", "accepted_totals", "rule_counts"}
    assert body["rule_counts"] == {"invalid_date": 1}
    assert body["accepted_totals"] == {
        "patients": 20,
        "conditions": 19,
        "medications": 20,
        "observations": 31,
    }
    last = body["last_ingest"]
    assert set(last) == {"ran_at", "source_files", "totals"}
    assert len(last["ran_at"]) > 10
    assert last["source_files"] == [
        "patients.csv",
        "conditions.csv",
        "medications.csv",
        "observations.csv",
    ]
    assert last["totals"]["read"] == 91
    assert last["totals"]["accepted"] == 90
    assert last["totals"]["rejected"] == 1
    assert last["totals"]["removed"] == 0
    assert "QRY-PAT-" not in response.text
    assert "QUERY-PAYER-SECRET" not in response.text
    assert str(rich_db.parent) not in response.text


def test_responses_never_include_individual_records_or_identifiers(
    rich_db: Path,
) -> None:
    with _client(rich_db) as client:
        responses = [
            client.post(
                "/api/v1/queries/aggregate",
                json={"group_by": "diagnosis", "filters": {"code": "44054006"}},
            ),
            client.post(
                "/api/v1/queries/aggregate",
                json={"group_by": "diagnosis", "filters": {}},
            ),
            client.get("/api/v1/queries/metformin-hba1c"),
            client.get("/api/v1/ingest/report"),
        ]

    combined = "\n".join(response.text for response in responses)
    for forbidden in (
        "QRY-PAT-",
        "QRY-ENC-",
        "QUERY-PAYER-SECRET",
        "Query",
        "patient_pseudo",
        "encounter_pseudo",
        "patient_id",
        "row_number",
    ):
        assert forbidden not in combined


def test_second_api_process_is_blocked_by_process_lock(rich_db: Path) -> None:
    settings = Settings(db_path=rich_db, hmac_key=KEY, min_group_size=10)
    first = create_app(settings)
    second = create_app(settings)

    with TestClient(first):
        with pytest.raises(DatabaseUnavailableError):
            with TestClient(second):
                pass


def test_aggregate_route_refuses_narrow_singling_filter(rich_db: Path) -> None:
    with _client(rich_db) as client:
        response = client.post(
            "/api/v1/queries/aggregate",
            json={"group_by": "diagnosis", "filters": {"code": "RARE01"}},
        )

    assert response.status_code == 403
    assert response.json() == {
        "error": "privacy_refusal",
        "reason": "count below minimum group size",
    }
    assert "rows" not in response.json()
    assert "2" not in response.text
    row = _audit_rows(rich_db)[0]
    assert row[0:3] == ("aggregate_query", "denied", "k_anonymity")
    details = _details(row[3])
    assert details["filter_keys"] == ["code"]
    assert "RARE01" not in json.dumps(details)


def test_quality_report_summarizes_ingest_and_query_decisions(rich_db: Path) -> None:
    with _client(rich_db) as client:
        client.post(
            "/api/v1/queries/aggregate",
            json={"group_by": "diagnosis", "filters": {"code": "44054006"}},
        )
        client.post("/api/v1/queries/aggregate", json={"group_by": "lab", "filters": {}})
        client.post(
            "/api/v1/queries/aggregate",
            json={"group_by": "diagnosis", "filters": {"code": "BAD-SECRET-VALUE!"}},
        )
        client.get("/api/v1/queries/metformin-hba1c")
        response = client.get("/api/v1/quality/report")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "last_ingest",
        "accepted_totals",
        "ingest_rule_counts",
        "query_audit",
    }
    assert body["ingest_rule_counts"] == {"invalid_date": 1}
    assert body["accepted_totals"] == {
        "patients": 20,
        "conditions": 19,
        "medications": 20,
        "observations": 31,
    }
    assert body["query_audit"] == {
        "total": 4,
        "allowed": 2,
        "denied": 2,
        "refusals_by_cause": {"k_anonymity": 1, "validation": 1},
        "by_action": {
            "aggregate_query": {"allowed": 1, "denied": 2},
            "metformin_hba1c_query": {"allowed": 1, "denied": 0},
        },
    }
    assert "44054006" not in response.text
    assert "BAD-SECRET-VALUE" not in response.text
    assert "QRY-PAT-" not in response.text


def test_query_rate_limit_returns_429_and_audits_without_client_address(
    rich_db: Path,
) -> None:
    with _client(rich_db, rate_limit_per_minute=2) as client:
        first = client.get("/api/v1/queries/metformin-hba1c")
        second = client.get("/api/v1/queries/metformin-hba1c")
        limited_research = client.get("/api/v1/queries/metformin-hba1c")
        limited_aggregate = client.post(
            "/api/v1/queries/aggregate",
            json={"group_by": "diagnosis", "filters": {"code": "44054006"}},
        )

    assert first.status_code == 200
    assert second.status_code == 200
    for response in (limited_research, limited_aggregate):
        assert response.status_code == 429
        assert response.json() == {
            "error": "rate_limited",
            "reason": "client query rate limit exceeded",
        }
        assert "12" not in response.text
        assert "10" not in response.text

    rows = _audit_rows(rich_db)
    assert rows[0][0:3] == ("metformin_hba1c_query", "allowed", None)
    assert rows[1][0:3] == ("metformin_hba1c_query", "allowed", None)
    assert rows[2][0:3] == ("metformin_hba1c_query", "denied", "rate_limited")
    assert rows[3][0:3] == ("aggregate_query", "denied", "rate_limited")
    for row in rows[2:]:
        details = _details(row[3])
        assert set(details) == {"endpoint", "min_group_size"}
        assert "testclient" not in json.dumps(details).lower()
