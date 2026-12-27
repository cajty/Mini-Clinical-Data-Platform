"""Canonical row fingerprinting and duplicate tracking."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.normalization import duplicates


def test_fingerprint_is_stable_across_key_order_and_nesting() -> None:
    first = {
        "patient": "PAT-TEST",
        "start_date": date(2020, 1, 2),
        "values": {"b": 2, "a": 1},
        "unit": None,
    }
    second = {
        "unit": None,
        "values": {"a": 1, "b": 2},
        "start_date": date(2020, 1, 2),
        "patient": "PAT-TEST",
    }
    fp = duplicates.row_fingerprint(first)
    assert fp == duplicates.row_fingerprint(second)
    assert len(fp) == 64
    assert int(fp, 16) >= 0
    assert "PAT-TEST" not in fp
    assert "2020-01-02" not in fp


def test_fingerprint_changes_with_values_and_datetime() -> None:
    base = {"value": 5.7, "unit": "%"}
    assert duplicates.row_fingerprint(base) != duplicates.row_fingerprint({**base, "value": 5.8})
    stamp = datetime(2020, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    assert duplicates.row_fingerprint({"stamp": stamp}) != duplicates.row_fingerprint(
        {"stamp": stamp.date()}
    )


def test_fingerprint_refuses_unsupported_and_nonfinite() -> None:
    with pytest.raises(TypeError):
        duplicates.row_fingerprint({"value": object()})
    with pytest.raises(ValueError):
        duplicates.row_fingerprint({"value": float("nan")})


def test_is_duplicate_records_first_then_detects_repeat() -> None:
    seen: set[str] = set()
    assert duplicates.is_duplicate(seen, "abc") is False
    assert duplicates.is_duplicate(seen, "abc") is True
    assert duplicates.is_duplicate(seen, "def") is False
    assert seen == {"abc", "def"}
