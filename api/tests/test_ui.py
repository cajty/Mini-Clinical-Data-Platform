"""Static console UI: served at /ui/ by the FastAPI app shell."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.core.db import connect_write, load_schema
from app.main import create_app

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "db" / "schema"


def _ui_client(tmp_path: Path) -> TestClient:
    db_path = tmp_path / "ui.duckdb"
    conn = connect_write(db_path)
    try:
        load_schema(conn, SCHEMA_DIR)
    finally:
        conn.close()
    app = create_app(Settings(db_path=db_path, hmac_key="test-ui-key"))
    return TestClient(app)


def test_root_redirects_to_ui(tmp_path: Path) -> None:
    with _ui_client(tmp_path) as client:
        response = client.get("/", follow_redirects=False)

    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/ui/"


def test_ui_assets_are_served_and_self_contained(tmp_path: Path) -> None:
    with _ui_client(tmp_path) as client:
        index = client.get("/ui/")
        script = client.get("/ui/app.js")
        styles = client.get("/ui/styles.css")

    assert index.status_code == 200
    assert "text/html" in index.headers["content-type"]
    assert "Clinical Data Console" in index.text
    assert "/ui/app.js" in index.text
    assert "/ui/styles.css" in index.text
    assert "https://" not in index.text
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert "metformin-hba1c" in script.text
    assert 'data-panel="agent"' in index.text
    assert 'id="agent-form"' in index.text
    assert 'id="agent-status-chip"' in index.text
    assert "Ask the data" in index.text
    assert "agent/ask" in script.text
    assert "loadAgentStatus" in script.text
    assert "agent-transcript" in script.text
    assert styles.status_code == 200
    assert "text/css" in styles.headers["content-type"]
    assert ".agent-transcript" in styles.text
