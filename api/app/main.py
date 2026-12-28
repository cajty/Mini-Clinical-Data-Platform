"""FastAPI application assembly for the Mini Clinical Data Platform."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.agent.router import router as agent_router
from app.config import Settings
from app.query_api.router import lifespan, register_error_handlers, router

__all__ = ["app", "create_app"]

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    application = FastAPI(
        title="Mini Clinical Data Platform",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.settings = settings or Settings.from_env()
    register_error_handlers(application)
    application.include_router(router)
    application.include_router(agent_router)

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if STATIC_DIR.is_dir():
        application.mount("/ui", StaticFiles(directory=STATIC_DIR, html=True), name="ui")

    @application.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/ui/")

    return application


app = create_app()
