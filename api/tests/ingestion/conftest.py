"""Shared paths for ingestion tests; all fixtures are tiny synthetic CSVs."""

from __future__ import annotations

from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parents[1]
FIXTURES_DIR = TESTS_DIR / "fixtures"
VALID_DIR = FIXTURES_DIR / "valid"
BAD_DIR = FIXTURES_DIR / "bad"
HMAC_KEY = "test-ingestion-key"

RAW_SENTINELS = (
    "RAW-PAT-001",
    "RAW-PAT-002",
    "RAW-PAT-003",
    "RAW-PAT-004",
    "RAW-PAT-101",
    "RAW-PAT-102",
    "RAW-PAT-UNKNOWN",
    "RAW-ENC-001",
    "RAW-ENC-002",
    "VALIDFIRST1",
    "VALIDLAST1",
    "111-11-1111",
    "DL-VALID-1",
    "PP-VALID-1",
    "1 Valid Street",
    "Valid Birthplace",
    "RAW-PAYER-SECRET",
    "REASON-1",
    "Reason Secret",
    "BADFIRST1",
    "BADLAST1",
    "555-00-0001",
    "RAW-PAYER-BAD",
    "HIGH",
    "mmol/mol",
    "2023-02-30",
)


@pytest.fixture
def valid_dir() -> Path:
    return VALID_DIR


@pytest.fixture
def bad_dir() -> Path:
    return BAD_DIR
