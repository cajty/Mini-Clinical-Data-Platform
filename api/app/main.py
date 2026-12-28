"""FastAPI application assembly for the Mini Clinical Data Platform."""

from __future__ import annotations

from fastapi import FastAPI

from app.agent.router import router as agent_router
from app.config import Settings
from app.query_api.router import lifespan, register_error_handlers, router

__all__ = ["app", "create_app"]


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

    return application


app = create_app()
