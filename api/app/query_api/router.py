"""FastAPI router plus app lifecycle and error wiring for the query API."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.db import connect_read_only, process_lock
from app.core.errors import AppError, PrivacyRefusalError, ValidationError
from app.core.logging import get_logger
from app.core.rest import app_error_response, error_response
from app.privacy.k_anonymity import refusal_body
from app.query_api.aggregate import run_aggregate
from app.query_api.models import (
    AggregateRequest,
    AggregateResponse,
    IngestReportResponse,
    QualityReportResponse,
    RefusalResponse,
    ResearchResponse,
)
from app.query_api.repo import (
    fetch_issue_summary,
    fetch_last_ingest,
    fetch_query_audit_summary,
    fetch_table_counts,
)
from app.query_api.research import run_research

router = APIRouter()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Hold the single-process DB lock; verify DB availability read-only."""
    settings = application.state.settings
    with process_lock(settings.db_path):
        conn = connect_read_only(settings.db_path)
        conn.close()
        logger.info("api started")
        try:
            yield
        finally:
            logger.info("api stopped")


def register_error_handlers(application: FastAPI) -> None:
    """Register single safe JSON handlers for AppError and request validation."""

    @application.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        logger.warning("app error", status_code=exc.status_code, cause=exc.cause)
        return app_error_response(exc)

    @application.exception_handler(RequestValidationError)
    async def handle_request_validation(
        _request: Request, _exc: RequestValidationError
    ) -> JSONResponse:
        logger.warning("request validation failed")
        return error_response(422, "invalid request", cause="validation")


def _refusal_response(min_group_size: int) -> JSONResponse:
    body = RefusalResponse(**refusal_body(min_group_size)).model_dump()
    return JSONResponse(body, status_code=403)


@router.post("/api/v1/queries/aggregate")
def aggregate_query(
    payload: AggregateRequest, http_request: Request
) -> JSONResponse:
    """POST whitelisted aggregate query; never returns individual records."""
    settings = http_request.app.state.settings
    try:
        rows = run_aggregate(
            settings.db_path,
            payload.group_by,
            payload.filters,
            settings.min_group_size,
        )
    except PrivacyRefusalError:
        return _refusal_response(settings.min_group_size)
    except ValidationError as exc:
        return error_response(exc.status_code, exc.detail, cause=exc.cause)
    response = AggregateResponse(group_by=payload.group_by, rows=rows).model_dump()
    return JSONResponse(response)


@router.get("/api/v1/queries/metformin-hba1c")
def research_metformin_hba1c(http_request: Request) -> JSONResponse:
    """GET research answer or privacy refusal."""
    settings = http_request.app.state.settings
    try:
        count = run_research(settings.db_path, settings.min_group_size)
    except PrivacyRefusalError:
        return _refusal_response(settings.min_group_size)
    return JSONResponse(ResearchResponse(count=count).model_dump())


@router.get("/api/v1/ingest/report")
def ingest_report(http_request: Request) -> JSONResponse:
    """GET ingest issue counts, accepted totals, and last ingest metadata."""
    settings = http_request.app.state.settings
    response = IngestReportResponse(
        last_ingest=fetch_last_ingest(settings.db_path),
        accepted_totals=fetch_table_counts(settings.db_path),
        rule_counts=fetch_issue_summary(settings.db_path),
    ).model_dump()
    return JSONResponse(response)


@router.get("/api/v1/quality/report")
def quality_report(http_request: Request) -> JSONResponse:
    """GET self-auditing ingest/query quality report (counts only)."""
    settings = http_request.app.state.settings
    response = QualityReportResponse(
        last_ingest=fetch_last_ingest(settings.db_path),
        accepted_totals=fetch_table_counts(settings.db_path),
        ingest_rule_counts=fetch_issue_summary(settings.db_path),
        query_audit=fetch_query_audit_summary(settings.db_path),
    ).model_dump()
    return JSONResponse(response)
