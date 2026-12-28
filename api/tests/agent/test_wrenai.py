"""WrenAI client contract and guarded agent integration (no live service)."""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app.agent.models import AgentAskRequest
from app.agent.service import ClinicalAgentService
from app.agent.wrenai import WrenAIClient, WrenAIError

COUNT_EXPR = "COUNT(DISTINCT p.patient_pseudo) AS patient_count"
GOOD_SQL = f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"


class _FakeResponse:
    def __init__(self, raw: bytes) -> None:
        self.raw = raw

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return self.raw


def _client() -> WrenAIClient:
    return WrenAIClient(
        url="https://wren.example/api/v1/generate_sql",
        project_id=42,
        api_key="wren-secret",
    )


def _capture(monkeypatch: pytest.MonkeyPatch, response: object) -> dict[str, object]:
    captured: dict[str, object] = {}

    def fake_urlopen(request: urllib.request.Request, timeout: int) -> _FakeResponse:
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["headers"] = {key.lower(): value for key, value in request.header_items()}
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        if isinstance(response, BaseException):
            raise response
        return _FakeResponse(json.dumps(response).encode("utf-8"))

    monkeypatch.setattr("app.agent.wrenai.urllib.request.urlopen", fake_urlopen)
    return captured


def test_wrenai_sends_only_question_and_project(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture(
        monkeypatch,
        {"sql": "SELECT 1 AS patient_count", "dialectSql": GOOD_SQL, "id": "x"},
    )
    sql = _client().generate_sql("How many patients by gender?")

    assert sql == GOOD_SQL
    assert captured["url"] == "https://wren.example/api/v1/generate_sql"
    assert captured["headers"]["authorization"] == "Bearer wren-secret"
    assert captured["headers"]["content-type"] == "application/json"
    assert captured["payload"] == {
        "projectId": 42,
        "question": "How many patients by gender?",
        "returnSqlDialect": True,
    }
    assert "wren-secret" not in repr(_client())


def test_wrenai_falls_back_to_sql_and_strips_fence(monkeypatch: pytest.MonkeyPatch) -> None:
    _capture(monkeypatch, {"sql": "```sql\n" + GOOD_SQL + "\n```"})
    assert _client().generate_sql("q") == GOOD_SQL


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ({"id": "x"}, "did not return DuckDB SQL"),
        ({"dialectSql": "   "}, "did not return DuckDB SQL"),
        ({"sql": 5}, "did not return DuckDB SQL"),
    ],
)
def test_wrenai_missing_sql(
    monkeypatch: pytest.MonkeyPatch, response: dict[str, object], message: str
) -> None:
    _capture(monkeypatch, response)
    with pytest.raises(WrenAIError) as info:
        _client().generate_sql("q")
    assert message in str(info.value)


def test_wrenai_http_error_is_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    error = urllib.error.HTTPError(
        "https://wren.example", 500, "upstream SECRET", {}, None  # type: ignore[arg-type]
    )
    _capture(monkeypatch, error)
    with pytest.raises(WrenAIError) as info:
        _client().generate_sql("q")
    assert str(info.value) == "WrenAI request was rejected"
    assert "SECRET" not in str(info.value)


def test_wrenai_network_and_invalid_json(monkeypatch: pytest.MonkeyPatch) -> None:
    _capture(monkeypatch, urllib.error.URLError("down"))
    with pytest.raises(WrenAIError, match="unavailable"):
        _client().generate_sql("q")

    def fake_urlopen(_request: object, timeout: int) -> _FakeResponse:
        assert timeout == 30
        return _FakeResponse(b"not-json")

    monkeypatch.setattr("app.agent.wrenai.urllib.request.urlopen", fake_urlopen)
    with pytest.raises(WrenAIError, match="invalid response"):
        _client().generate_sql("q")


def test_wrenai_question_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    _capture(monkeypatch, {"sql": GOOD_SQL})
    with pytest.raises(WrenAIError):
        _client().generate_sql("   ")
    with pytest.raises(WrenAIError):
        _client().generate_sql("x" * 2001)


class _FakeWrenAI:
    def __init__(self, sql: str) -> None:
        self.sql = sql
        self.questions: list[str] = []

    def generate_sql(self, question: str) -> str:
        self.questions.append(question)
        return self.sql


def _service(agent_db: Path, client: _FakeWrenAI) -> ClinicalAgentService:
    return ClinicalAgentService(
        db_path=agent_db,
        min_group_size=3,
        model_name="openai:test",
        model=FunctionModel(_scripted),
        wrenai_client=client,  # type: ignore[arg-type]
    )


def _scripted(messages: object, _info: object) -> ModelResponse:
    last = messages[-1]  # type: ignore[index]
    if any(getattr(part, "part_kind", "") == "tool-return" for part in getattr(last, "parts", [])):
        return ModelResponse(parts=[TextPart("WrenAI SQL ran through the guard.")])
    return ModelResponse(
        parts=[
            ToolCallPart(
                tool_name="query_with_wren",
                args=json.dumps({"question": "How many patients by gender?"}),
            )
        ]
    )


def test_wrenai_sql_runs_through_guard_and_evidence(agent_db: Path) -> None:
    client = _FakeWrenAI(GOOD_SQL)
    service = _service(agent_db, client)
    response = __import__("asyncio").run(
        service.ask(AgentAskRequest(question="How many patients by gender?"))
    )

    assert client.questions == ["How many patients by gender?"]
    assert response.answer == "WrenAI SQL ran through the guard."
    assert len(response.queries) == 1
    assert response.queries[0].status == "allowed"
    assert response.queries[0].sql == GOOD_SQL
    assert response.queries[0].rows == [
        {"gender": "F", "patient_count": 3},
        {"gender": "M", "patient_count": 3},
    ]


def test_unsafe_wrenai_sql_is_still_refused(agent_db: Path) -> None:
    client = _FakeWrenAI("SELECT * FROM patients")
    service = _service(agent_db, client)
    response = __import__("asyncio").run(
        service.ask(AgentAskRequest(question="Dump patients"))
    )

    assert response.queries[0].status == "refused"
    assert response.queries[0].reason == "invalid_sql"
    assert response.queries[0].rows is None
