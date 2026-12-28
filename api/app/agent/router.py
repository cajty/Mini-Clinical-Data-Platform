"""HTTP endpoints for the clinical data agent."""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from app.agent.models import (
    AgentAskRequest,
    AgentAskResponse,
    AgentStatusResponse,
)
from app.agent.service import (
    AgentProviderError,
    AgentUnavailableError,
    ClinicalAgentService,
)
from app.agent.wrenai import WrenAIClient
from app.privacy.audit import record_query_audit
from app.privacy.rate_limit import ClientRateLimiter, client_key

ASK_ACTION = "agent_ask"
ENDPOINT = "/api/v1/agent/ask"

router = APIRouter()
_SERVICE_LOCK = threading.Lock()
_LIMITER_LOCK = threading.Lock()


def _audit_ask(
    db_path: Path,
    result: str,
    cause: str | None,
    min_group_size: int,
) -> None:
    record_query_audit(
        db_path,
        ASK_ACTION,
        result,
        cause=cause,
        details={"endpoint": ENDPOINT, "min_group_size": min_group_size},
    )


def _get_service(request: Request) -> ClinicalAgentService:
    settings = request.app.state.settings
    if not settings.agent_model:
        raise AgentUnavailableError("agent is not configured")
    service = getattr(request.app.state, "agent_service", None)
    if service is not None:
        return service
    with _SERVICE_LOCK:
        service = getattr(request.app.state, "agent_service", None)
        if service is None:
            try:
                wrenai_client = None
                if settings.wrenai_url:
                    wrenai_client = WrenAIClient(
                        url=settings.wrenai_url,
                        project_id=settings.wrenai_project_id,
                        api_key=settings.wrenai_api_key,
                    )
                service = ClinicalAgentService(
                    db_path=settings.db_path,
                    min_group_size=settings.min_group_size,
                    model_name=settings.agent_model,
                    wrenai_client=wrenai_client,
                )
            except Exception as exc:
                raise AgentUnavailableError("agent provider is not configured") from exc
            request.app.state.agent_service = service
    return service


def _get_limiter(request: Request) -> ClientRateLimiter:
    limiter = getattr(request.app.state, "agent_rate_limiter", None)
    if limiter is not None:
        return limiter
    with _LIMITER_LOCK:
        limiter = getattr(request.app.state, "agent_rate_limiter", None)
        if limiter is None:
            limiter = ClientRateLimiter(
                request.app.state.settings.agent_rate_limit_per_minute
            )
            request.app.state.agent_rate_limiter = limiter
    return limiter


def _rate_limited_response() -> JSONResponse:
    return JSONResponse(
        {"error": "rate_limited", "reason": "client agent rate limit exceeded"},
        status_code=429,
    )


async def _run_ask(
    request: Request, payload: AgentAskRequest
) -> AgentAskResponse:
    settings = request.app.state.settings
    service = _get_service(request)
    host = request.client.host if request.client else None
    if not _get_limiter(request).allow(client_key(host)):
        _audit_ask(settings.db_path, "denied", "rate_limited", settings.min_group_size)
        raise _RateLimited()
    try:
        response = await service.ask(payload)
    except AgentUnavailableError:
        _audit_ask(
            settings.db_path, "denied", "agent_unavailable", settings.min_group_size
        )
        raise
    except AgentProviderError:
        _audit_ask(
            settings.db_path, "denied", "provider_error", settings.min_group_size
        )
        raise
    _audit_ask(settings.db_path, "allowed", None, settings.min_group_size)
    return response


class _RateLimited(Exception):
    """Internal signal so the route can return the fixed 429 response."""


@router.get("/api/v1/agent/status")
def agent_status(request: Request) -> JSONResponse:
    """Report whether a model is configured without contacting the provider."""
    model = request.app.state.settings.agent_model or None
    body = AgentStatusResponse(enabled=bool(model), model=model).model_dump()
    return JSONResponse(body)


@router.post("/api/v1/agent/ask")
async def agent_ask(payload: AgentAskRequest, request: Request) -> JSONResponse:
    """Ask one question; return the model answer and server-captured evidence."""
    try:
        response = await _run_ask(request, payload)
    except _RateLimited:
        return _rate_limited_response()
    return JSONResponse(response.model_dump())
