"""App shell: health, error handler, lifespan DB check, and process lock."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.db import connect_write, load_schema, process_lock
from app.core.errors import DatabaseUnavailableError, ValidationError
from app.main import create_app

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "db" / "schema"


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "app.duckdb"
    conn = connect_write(path)
    try:
        load_schema(conn, SCHEMA_DIR)
    finally:
        conn.close()
    return path


def _settings(db_path: Path) -> Settings:
    return Settings(db_path=db_path, hmac_key="test-key", min_group_size=10)


def test_app_includes_health_route() -> None:
    from app import main

    found = {
        (route.path, method)
        for route in main.app.routes
        if hasattr(route, "methods")
        for method in route.methods
    }
    assert ("/health", "GET") in found


def test_health_and_lifespan_lock(db_path: Path) -> None:
    app = create_app(_settings(db_path))
    assert app.state.settings.db_path == db_path

    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        with pytest.raises(DatabaseUnavailableError):
            with process_lock(db_path):
                pass

    with process_lock(db_path):
        pass


def test_lifespan_fails_when_database_missing(tmp_path: Path) -> None:
    missing = tmp_path / "missing.duckdb"
    app = create_app(_settings(missing))

    with pytest.raises(DatabaseUnavailableError):
        with TestClient(app):
            pass
    assert not missing.exists()


def test_app_error_handler_returns_safe_json(db_path: Path) -> None:
    app = create_app(_settings(db_path))

    @app.get("/boom")
    def boom() -> dict[str, str]:
        raise ValidationError("bad input")

    with TestClient(app) as client:
        response = client.get("/boom")

    assert response.status_code == 422
    assert response.json() == {"detail": "bad input", "cause": "validation"}
