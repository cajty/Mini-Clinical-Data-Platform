"""Hashed row references for ingest issues."""

from __future__ import annotations

import re

from app.privacy import row_hash


def test_row_reference_is_deterministic_hex_and_value_free() -> None:
    first = row_hash.row_reference("observations.csv", 7)
    second = row_hash.row_reference("observations.csv", 7)

    assert first == second
    assert re.fullmatch(r"[0-9a-f]{64}", first)
    assert "observations.csv" not in first
    assert first != "observations.csv:7"


def test_row_reference_differs_by_file_and_row() -> None:
    base = row_hash.row_reference("patients.csv", 1)
    assert base != row_hash.row_reference("patients.csv", 2)
    assert base != row_hash.row_reference("patients.csv", 10)
    assert base != row_hash.row_reference("conditions.csv", 1)
