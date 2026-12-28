"""Pydantic AI service behaviour with scripted models (no network)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app.agent.models import (
    MAX_ANSWER_CHARS,
    AgentAskRequest,
    AgentTurn,
)
from app.agent.service import (
    AgentProviderError,
    AgentUnavailableError,
    ClinicalAgentService,
)
from app.core.errors import AppError

COUNT_EXPR = "COUNT(DISTINCT p.patient_pseudo) AS patient_count"
GOOD_SQL = f"SELECT p.gender AS gender, {COUNT_EXPR} FROM patients p GROUP BY p.gender"
SMALL_SQL = (
    f"SELECT c.description AS diagnosis, {COUNT_EXPR} "
    "FROM conditions c JOIN patients p ON p.patient_pseudo = c.patient_pseudo "
    "GROUP BY c.description"
)


def _tool_return(messages: list[object]) -> object | None:
    last = messages[-1]
    for part in getattr(last, "parts", []):
        if getattr(part, "part_kind", "") == "tool-return":
            return part
    return None


def _tool_call(sql: str) -> ModelResponse:
    return ModelResponse(
        parts=[
            ToolCallPart(
                tool_name="query_clinical_data",
                args=json.dumps({"sql": sql}),
            )
        ]
    )


def _text(value: str) -> ModelResponse:
    return ModelResponse(parts=[TextPart(value)])


def _service(
    db_path: Path,
    function: object,
    *,
    min_group_size: int = 3,
) -> ClinicalAgentService:
    return ClinicalAgentService(
        db_path=db_path,
        min_group_size=min_group_size,
        model_name="openai:test",
        model=FunctionModel(function),  # type: ignore[arg-type]
    )


def _ask(service: ClinicalAgentService, **kwargs: object) -> object:
    request = AgentAskRequest(question="How many patients?", **kwargs)
    return asyncio.run(service.ask(request))


def test_tool_call_returns_answer_and_evidence(agent_db: Path) -> None:
    def scripted(messages: object, _info: object) -> ModelResponse:
        if _tool_return(messages) is None:  # type: ignore[arg-type]
            return _tool_call(GOOD_SQL)
        return _text("Three female and three male patients.")

    response = _ask(_service(agent_db, scripted))
    assert response.answer == "Three female and three male patients."
    assert len(response.queries) == 1
    evidence = response.queries[0]
    assert evidence.status == "allowed"
    assert evidence.sql == GOOD_SQL
    assert evidence.rows == [
        {"gender": "F", "patient_count": 3},
        {"gender": "M", "patient_count": 3},
    ]


def test_refusal_observation_has_no_counts(agent_db: Path) -> None:
    seen: dict[str, object] = {}

    def scripted(messages: object, _info: object) -> ModelResponse:
        returned = _tool_return(messages)  # type: ignore[arg-type]
        if returned is None:
            return _tool_call(SMALL_SQL)
        seen["content"] = getattr(returned, "content")
        return _text("I cannot answer at that granularity.")

    response = _ask(_service(agent_db, scripted))
    content = seen["content"]
    assert isinstance(content, dict)
    assert content["status"] == "refused"
    assert content["reason"] == "privacy_refusal"
    assert "rows" not in content
    assert "2" not in str(content)
    assert "3" not in str(content)
    assert "zero" in str(content).lower()
    assert "not reportable" in str(content).lower()
    assert response.queries[0].status == "refused"
    assert response.queries[0].reason == "privacy_refusal"
    assert response.queries[0].rows is None


def test_model_can_retry_after_refusal(agent_db: Path) -> None:
    def scripted(messages: object, _info: object) -> ModelResponse:
        returned = _tool_return(messages)  # type: ignore[arg-type]
        if returned is None:
            return _tool_call(SMALL_SQL)
        content = getattr(returned, "content", {})
        if isinstance(content, dict) and content.get("status") == "refused":
            return _tool_call(GOOD_SQL)
        return _text("Broadened to gender.")

    response = _ask(_service(agent_db, scripted))
    assert [item.status for item in response.queries] == ["refused", "allowed"]
    assert response.answer == "Broadened to gender."


def test_history_is_bounded_context_in_prompt(agent_db: Path) -> None:
    captured: dict[str, str] = {}

    def scripted(messages: object, _info: object) -> ModelResponse:
        captured["prompt"] = json.dumps(
            [str(part.content) for msg in messages for part in getattr(msg, "parts", [])]
        )
        return _text("Follow-up answered.")

    request = AgentAskRequest(
        question="What about men?",
        history=[
            AgentTurn(question="How many patients?", answer="Six in total."),
        ],
    )
    response = asyncio.run(_service(agent_db, scripted).ask(request))
    assert response.answer == "Follow-up answered."
    assert "<conversation_history>" in captured["prompt"]
    assert "How many patients?" in captured["prompt"]
    assert "What about men?" in captured["prompt"]


def test_provider_failure_is_mapped_safely(agent_db: Path) -> None:
    from pydantic_ai.exceptions import ModelConnectionError

    def failing(_messages: object, _info: object) -> ModelResponse:
        raise ModelConnectionError("fake-model", "SECRET provider body")

    with pytest.raises(AgentProviderError) as info:
        _ask(_service(agent_db, failing))
    assert "SECRET" not in info.value.detail


def test_database_unavailable_aborts_request(agent_db: Path) -> None:
    missing = agent_db.with_name("missing.duckdb")

    def scripted(messages: object, _info: object) -> ModelResponse:
        returned = _tool_return(messages)  # type: ignore[arg-type]
        if returned is None:
            return _tool_call(GOOD_SQL)
        return _text("I could not query the database.")

    with pytest.raises(AgentUnavailableError):
        _ask(_service(missing, scripted))


def test_long_answer_is_capped(agent_db: Path) -> None:
    def scripted(_messages: object, _info: object) -> ModelResponse:
        return _text("x" * (MAX_ANSWER_CHARS + 50))

    response = _ask(_service(agent_db, scripted))
    assert response.answer.endswith("[Answer truncated]")
    assert len(response.answer) < MAX_ANSWER_CHARS + 50


def test_logs_do_not_contain_question_or_sql(
    agent_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    records: list[tuple[str, dict[str, object]]] = []

    class Recorder:
        def info(self, message: str, **fields: object) -> None:
            records.append((message, fields))

    from app.agent import service as service_module

    monkeypatch.setattr(service_module, "logger", Recorder())

    def scripted(messages: object, _info: object) -> ModelResponse:
        if _tool_return(messages) is None:  # type: ignore[arg-type]
            return _tool_call(GOOD_SQL)
        return _text("Answer with SECRET-QUESTION hidden.")

    request = AgentAskRequest(question="SECRET-QUESTION")
    asyncio.run(_service(agent_db, scripted).ask(request))
    text = str(records)
    assert "SECRET-QUESTION" not in text
    assert "SELECT" not in text
    assert any(fields.get("outcome") == "ok" for _, fields in records)


def test_tool_call_limit_is_enforced(agent_db: Path) -> None:
    def scripted(_messages: object, _info: object) -> ModelResponse:
        return _tool_call(GOOD_SQL)

    with pytest.raises(AgentProviderError):
        _ask(_service(agent_db, scripted))


def test_google_gla_alias_is_normalised() -> None:
    from app.agent.service import _normalise_model_name

    assert _normalise_model_name("google-gla:gemini-2.5-flash") == "google:gemini-2.5-flash"
    assert _normalise_model_name("openai:gpt-4.1-mini") == "openai:gpt-4.1-mini"


def test_privacy_refusal_retry_cap(agent_db: Path) -> None:
    seen: dict[str, object] = {}

    def scripted(messages: object, _info: object) -> ModelResponse:
        returned = _tool_return(messages)  # type: ignore[arg-type]
        if returned is None:
            return _tool_call(SMALL_SQL)
        content = getattr(returned, "content", {})
        if isinstance(content, dict) and content.get("reason") == "retry_limit":
            seen["blocked"] = content
            return _text("That breakdown cannot be reported safely.")
        return _tool_call(SMALL_SQL)

    response = _ask(_service(agent_db, scripted))
    blocked = seen["blocked"]
    assert isinstance(blocked, dict)
    assert blocked["status"] == "refused"
    assert response.answer == "That breakdown cannot be reported safely."
    assert len(response.queries) == 3
    assert all(item.reason == "privacy_refusal" for item in response.queries)


def test_get_query_skill_tool(agent_db: Path) -> None:
    seen: dict[str, object] = {}

    def scripted(messages: object, _info: object) -> ModelResponse:
        returned = _tool_return(messages)  # type: ignore[arg-type]
        if returned is None:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="get_query_skill",
                        args=json.dumps({"topic": "recipes"}),
                    )
                ]
            )
        seen["content"] = getattr(returned, "content")
        return _text("Skill loaded.")

    response = _ask(_service(agent_db, scripted))
    content = seen["content"]
    assert isinstance(content, dict)
    assert content["topic"] == "recipes"
    assert any(item["name"] == "first_metformin_hba1c" for item in content["content"])
    assert response.queries == []


def test_run_query_recipe_tool(agent_db: Path) -> None:
    def scripted(messages: object, _info: object) -> ModelResponse:
        returned = _tool_return(messages)  # type: ignore[arg-type]
        if returned is None:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="run_query_recipe",
                        args=json.dumps(
                            {"recipe": "patient_counts", "breakdown_by": "gender"}
                        ),
                    )
                ]
            )
        return _text("Three female and three male patients.")

    response = _ask(_service(agent_db, scripted))
    assert response.answer == "Three female and three male patients."
    assert len(response.queries) == 1
    evidence = response.queries[0]
    assert evidence.status == "allowed"
    assert "FROM patients p" in evidence.sql
    assert evidence.rows == [
        {"gender": "F", "patient_count": 3},
        {"gender": "M", "patient_count": 3},
    ]


def test_invalid_recipe_observation(agent_db: Path) -> None:
    seen: dict[str, object] = {}

    def scripted(messages: object, _info: object) -> ModelResponse:
        returned = _tool_return(messages)  # type: ignore[arg-type]
        if returned is None:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="run_query_recipe",
                        args=json.dumps({"recipe": "condition_cohort"}),
                    )
                ]
            )
        seen["content"] = getattr(returned, "content")
        return _text("Need a condition code.")

    response = _ask(_service(agent_db, scripted))
    content = seen["content"]
    assert isinstance(content, dict)
    assert content["reason"] == "invalid_recipe"
    assert "condition_code" in str(content["message"])
    assert response.queries == []


def test_query_aggregate_tool(agent_db: Path) -> None:
    def scripted(messages: object, _info: object) -> ModelResponse:
        returned = _tool_return(messages)  # type: ignore[arg-type]
        if returned is None:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="query_aggregate",
                        args=json.dumps(
                            {
                                "spec": {
                                    "base": "patients",
                                    "metric": "patient_count",
                                    "group_by": ["gender"],
                                }
                            }
                        ),
                    )
                ]
            )
        return _text("Three female and three male patients.")

    response = _ask(_service(agent_db, scripted))
    assert response.answer == "Three female and three male patients."
    assert len(response.queries) == 1
    evidence = response.queries[0]
    assert evidence.status == "allowed"
    assert evidence.rows == [
        {"gender": "F", "patient_count": 3},
        {"gender": "M", "patient_count": 3},
    ]


def test_query_aggregate_invalid_spec_observation(agent_db: Path) -> None:
    seen: dict[str, object] = {}

    def scripted(messages: object, _info: object) -> ModelResponse:
        returned = _tool_return(messages)  # type: ignore[arg-type]
        if returned is None:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="query_aggregate",
                        args=json.dumps(
                            {"spec": {"base": "patients", "group_by": ["drug_name"]}}
                        ),
                    )
                ]
            )
        seen["content"] = getattr(returned, "content")
        return _text("That grouping is not supported.")

    response = _ask(_service(agent_db, scripted))
    content = seen["content"]
    assert isinstance(content, dict)
    assert content["reason"] == "invalid_query_spec"
    assert "drug_name" in str(content["message"])
    assert response.queries == []
