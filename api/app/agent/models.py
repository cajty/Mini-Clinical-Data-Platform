"""Pydantic models for the clinical data agent API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_QUESTION_CHARS = 2000
MAX_HISTORY_TURNS = 4
MAX_HISTORY_ANSWER_CHARS = 4000
MAX_HISTORY_CHARS = 12_000
MAX_ANSWER_CHARS = 8000


class AgentTurn(BaseModel):
    """One prior question/answer pair supplied by the browser."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    answer: str = Field(min_length=1, max_length=MAX_HISTORY_ANSWER_CHARS)

    @field_validator("question", "answer")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must not be blank")
        return text


class AgentAskRequest(BaseModel):
    """A question plus bounded, caller-supplied conversation history."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    history: list[AgentTurn] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)

    @field_validator("question")
    @classmethod
    def _strip_question(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("question must not be blank")
        return text

    @model_validator(mode="after")
    def _limit_history_size(self) -> "AgentAskRequest":
        total = sum(len(turn.question) + len(turn.answer) for turn in self.history)
        if total > MAX_HISTORY_CHARS:
            raise ValueError("history is too large")
        return self


class QueryEvidence(BaseModel):
    """Server-captured record of one model-authored SQL attempt."""

    model_config = ConfigDict(extra="forbid")

    sql: str
    status: Literal["allowed", "refused"]
    reason: str | None = None
    columns: list[str] | None = None
    rows: list[dict[str, object]] | None = None


class AgentAskResponse(BaseModel):
    """Final model answer plus trusted query evidence."""

    model_config = ConfigDict(extra="forbid")

    answer: str
    queries: list[QueryEvidence]


class AgentStatusResponse(BaseModel):
    """Whether the agent is configured; never includes credentials."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    model: str | None
