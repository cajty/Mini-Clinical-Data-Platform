"""Shared temp DuckDB fixture with the project schema for privacy tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.db import connect_write, load_schema

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "db" / "schema"


@pytest.fixture
def schema_db_path(tmp_path: Path) -> Path:
    path = tmp_path / "privacy.duckdb"
    conn = connect_write(path)
    try:
        load_schema(conn, SCHEMA_DIR)
    finally:
        conn.close()
    return path
