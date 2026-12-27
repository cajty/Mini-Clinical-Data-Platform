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
from app.privacy.rate_limit import ClientRateLimiter, client_key
from app.query_api.aggregate import (
    ACTION as AGGREGATE_ACTION,
    ENDPOINT as AGGREGATE_ENDPOINT,
    run_aggregate,
)
from app.query_api.guard import audit_rate_limited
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
from app.query_api.research import (
    ACTION as RESEARCH_ACTION,
    ENDPOINT as RESEARCH_ENDPOINT,
    run_research,
)

router = APIRouter()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Hold the single-process DB lock; verify DB availability read-only."""
    settings = application.state.settings
    application.state.rate_limiter = ClientRateLimiter(settings.rate_limit_per_minute)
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


def _rate_limited_response() -> JSONResponse:
    body = RefusalResponse(
        error="rate_limited",
        reason="client query rate limit exceeded",
    ).model_dump()
    return JSONResponse(body, status_code=429)


def _check_rate_limit(
    http_request: Request,
    action: str,
    endpoint: str,
) -> JSONResponse | None:
    settings = http_request.app.state.settings
    host = http_request.client.host if http_request.client else None
    limiter = http_request.app.state.rate_limiter
    if limiter.allow(client_key(host)):
        return None
    audit_rate_limited(settings.db_path, action, endpoint, settings.min_group_size)
    return _rate_limited_response()


@router.post("/api/v1/queries/aggregate")
def aggregate_query(
    payload: AggregateRequest, http_request: Request
) -> JSONResponse:
    """POST whitelisted aggregate query; never returns individual records."""
    settings = http_request.app.state.settings
    limited = _check_rate_limit(http_request, AGGREGATE_ACTION, AGGREGATE_ENDPOINT)
    if limited is not None:
        return limited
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
    limited = _check_rate_limit(http_request, RESEARCH_ACTION, RESEARCH_ENDPOINT)
    if limited is not None:
        return limited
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
