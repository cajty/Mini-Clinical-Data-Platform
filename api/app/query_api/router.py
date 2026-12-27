"""FastAPI router plus app lifecycle and error wiring for the query API."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.db import connect_read_only, process_lock
from app.core.errors import AppError
from app.core.logging import get_logger
from app.core.rest import app_error_response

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
    """Register the single AppError -> JSON response handler."""

    @application.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        logger.warning("app error", status_code=exc.status_code, cause=exc.cause)
        return app_error_response(exc)
