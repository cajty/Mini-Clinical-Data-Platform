"""Blank-value and required-field policy helpers."""

from __future__ import annotations

import pytest

from app.normalization import blanks


@pytest.mark.parametrize("value", [None, "", " ", "\t\n"])
def test_is_blank_true(value: str | None) -> None:
    assert blanks.is_blank(value) is True


@pytest.mark.parametrize("value", ["0", " x ", "false"])
def test_is_blank_false(value: str) -> None:
    assert blanks.is_blank(value) is False


def test_missing_required_preserves_policy_order() -> None:
    row = {"START": "2020-01-02", "PATIENT": "  ", "CODE": "4548-4"}
    required = ["START", "PATIENT", "CODE", "ENCOUNTER"]
    assert blanks.missing_required(row, required) == ["PATIENT", "ENCOUNTER"]


def test_missing_required_returns_empty_when_complete() -> None:
    row = {"START": "2020-01-02", "STOP": ""}
    assert blanks.missing_required(row, ["START"]) == []
    assert blanks.missing_required(row, []) == []


def test_missing_required_does_not_return_values() -> None:
    row = {"SECRET": "do-not-echo"}
    assert blanks.missing_required(row, ["SECRET"]) == []
    assert blanks.missing_required({"SECRET": ""}, ["SECRET"]) == ["SECRET"]
