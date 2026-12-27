"""Pydantic request and response models for the privacy-safe query API."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class AggregateRequest(BaseModel):
    """Whitelisted aggregate request; unknown top-level keys are rejected."""

    model_config = ConfigDict(extra="forbid")

    group_by: str
    filters: dict[str, str | bool | int | float] = Field(default_factory=dict)


class AggregateRow(BaseModel):
    """One aggregate cell: group key/label and distinct patient count."""

    key: str
    label: str
    patient_count: int


class AggregateResponse(BaseModel):
    """Aggregate query result; rows are cells, never individual records."""

    group_by: str
    rows: list[AggregateRow]


class ResearchResponse(BaseModel):
    """Allowed research answer."""

    count: int


class RefusalResponse(BaseModel):
    """Small-cell refusal body; contains no count or threshold number."""

    error: str
    reason: str


class IngestReportResponse(BaseModel):
    """Counts-only ingest quality report."""

    last_ingest: dict[str, object] | None
    accepted_totals: dict[str, int]
    rule_counts: dict[str, int]


class QualityReportResponse(BaseModel):
    """Self-auditing ingest/query quality report (counts only)."""

    last_ingest: dict[str, object] | None
    accepted_totals: dict[str, int]
    ingest_rule_counts: dict[str, int]
    query_audit: dict[str, object]
