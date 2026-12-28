"""Agent HTTP routes: status, validation, rate limiting, errors, audit."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from app.agent.models import AgentAskResponse, QueryEvidence
from app.agent.service import AgentProviderError, AgentUnavailableError
from app.config import Settings
from app.main import create_app


class StubService:
    """Async stand-in for ClinicalAgentService; records payloads."""

    def __init__(self, response: AgentAskResponse | None = None, error: Exception | None = None) -> None:
        self.response = response or AgentAskResponse(answer="ok", queries=[])
        self.error = error
        self.requests: list[object] = []

    async def ask(self, request: object) -> AgentAskResponse:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return self.response


def _app(
    db_path: Path,
    *,
    model: str = "openai:test",
    rate_limit: int = 2,
    service: StubService | None = None,
):
    settings = Settings(
        db_path=db_path,
        hmac_key="test-agent-key",
        min_group_size=3,
        agent_model=model,
        agent_rate_limit_per_minute=rate_limit,
    )
    application = create_app(settings)
    if service is not None:
        application.state.agent_service = service
    return application


def _audit(db_path: Path) -> list[tuple[object, ...]]:
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        return conn.execute(
            "SELECT action, result, cause, CAST(details AS VARCHAR) "
            "FROM query_audit ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def test_status_and_disabled_ask(agent_db: Path) -> None:
    application = _app(agent_db, model="")
    with TestClient(application) as client:
        status = client.get("/api/v1/agent/status")
        ask = client.post("/api/v1/agent/ask", json={"question": "How many patients?"})

    assert status.status_code == 200
    assert status.json() == {"enabled": False, "model": None}
    assert ask.status_code == 503
    assert ask.json() == {"detail": "agent is not configured", "cause": "agent_unavailable"}
    assert _audit(agent_db) == []


def test_status_enabled_and_successful_ask_audits_safely(agent_db: Path) -> None:
    evidence = QueryEvidence(
        sql="SELECT ...",
        status="allowed",
        columns=["gender", "patient_count"],
        rows=[{"gender": "F", "patient_count": 3}],
    )
    stub = StubService(AgentAskResponse(answer="Three patients.", queries=[evidence]))
    with TestClient(_app(agent_db, service=stub)) as client:
        status = client.get("/api/v1/agent/status")
        response = client.post(
            "/api/v1/agent/ask",
            json={
                "question": "SECRET-QUESTION how many?",
                "history": [{"question": "Earlier?", "answer": "Earlier answer."}],
            },
        )

    assert status.json() == {"enabled": True, "model": "openai:test"}
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "Three patients."
    assert body["queries"] == [evidence.model_dump(mode="json")]
    rows = _audit(agent_db)
    assert rows == [
        (
            "agent_ask",
            "allowed",
            None,
            '{"endpoint":"/api/v1/agent/ask","min_group_size":3}',
        )
    ]
    assert "SECRET-QUESTION" not in json.dumps(rows)


@pytest.mark.parametrize(
    "payload",
    [
        {"question": "   "},
        {},
        {"question": "x", "extra": 1},
        {"question": "x" * 2001},
        {"question": "x", "history": [{"question": "q", "answer": "a"}] * 5},
        {"question": "x", "history": [{"question": "q" * 2000, "answer": "a" * 4000}] * 3},
    ],
)
def test_validation_limits(agent_db: Path, payload: dict[str, object]) -> None:
    stub = StubService()
    with TestClient(_app(agent_db, service=stub)) as client:
        response = client.post("/api/v1/agent/ask", json=payload)

    assert response.status_code == 422
    assert response.json() == {"detail": "invalid request", "cause": "validation"}
    assert stub.requests == []


def test_rate_limit_is_429_and_audited(agent_db: Path) -> None:
    stub = StubService()
    with TestClient(_app(agent_db, rate_limit=2, service=stub)) as client:
        first = client.post("/api/v1/agent/ask", json={"question": "one"})
        second = client.post("/api/v1/agent/ask", json={"question": "two"})
        third = client.post("/api/v1/agent/ask", json={"question": "SECRET-QUESTION three"})

    assert [first.status_code, second.status_code] == [200, 200]
    assert third.status_code == 429
    assert third.json() == {
        "error": "rate_limited",
        "reason": "client agent rate limit exceeded",
    }
    assert len(stub.requests) == 2
    rows = _audit(agent_db)
    assert [row[1:3] for row in rows] == [
        ("allowed", None),
        ("allowed", None),
        ("denied", "rate_limited"),
    ]
    assert "SECRET-QUESTION" not in json.dumps(rows)


def test_provider_error_is_generic_and_audited(agent_db: Path) -> None:
    stub = StubService(error=AgentProviderError("agent provider request failed"))
    with TestClient(_app(agent_db, service=stub)) as client:
        response = client.post("/api/v1/agent/ask", json={"question": "q"})

    assert response.status_code == 502
    assert response.json() == {
        "detail": "agent provider request failed",
        "cause": "provider_error",
    }
    assert _audit(agent_db)[0][1:3] == ("denied", "provider_error")


def test_unavailable_error_is_audited(agent_db: Path) -> None:
    stub = StubService(error=AgentUnavailableError("database is not available"))
    with TestClient(_app(agent_db, service=stub)) as client:
        response = client.post("/api/v1/agent/ask", json={"question": "q"})

    assert response.status_code == 503
    assert _audit(agent_db)[0][1:3] == ("denied", "agent_unavailable")


@pytest.mark.parametrize("value", [None, ""])
def test_missing_provider_key_fails_safely(
    agent_db: Path, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    if value is not None:
        monkeypatch.setenv("OPENAI_API_KEY", value)
    with TestClient(_app(agent_db, model="openai:gpt-4.1-mini")) as client:
        response = client.post("/api/v1/agent/ask", json={"question": "q"})

    assert response.status_code == 503
    assert response.json()["cause"] == "agent_unavailable"
    assert "OPENAI_API_KEY" not in response.text
