"""LOINC canonical units and finite numeric parsing."""

from __future__ import annotations

import math

import pytest

from app.normalization import units


def test_canonical_units_for_registered_codes() -> None:
    assert units.canonical_unit("4548-4") == "%"
    assert units.canonical_unit(" 4548-4 ") == "%"
    assert units.canonical_unit("8462-4") == "mm[Hg]"
    assert units.canonical_unit("33914-3") == "mL/min/{1.73_m2}"
    assert units.canonical_unit("10834-0") == "g/L"
    assert units.canonical_unit("6768-6") == "U/L"


@pytest.mark.parametrize("code", ["QALY", "DALY", "QOLS", "72166-2", "99999-9"])
def test_unknown_or_non_lab_codes_have_no_canonical_unit(code: str) -> None:
    assert units.canonical_unit(code) is None


def test_units_registry_is_nonempty_and_clean() -> None:
    assert "4548-4" in units.CANONICAL_UNITS
    assert "QALY" not in units.CANONICAL_UNITS
    assert all(code.strip() and unit.strip() for code, unit in units.CANONICAL_UNITS.items())


@pytest.mark.parametrize(
    ("code", "unit", "expected"),
    [
        ("4548-4", "%", True),
        ("4548-4", " % ", True),
        ("4548-4", "mmol/mol", False),
        ("4548-4", "mg/dL", False),
        ("4548-4", "", False),
        ("33914-3", "mL/min/{1.73_m2}", True),
        ("33914-3", "mL/min", False),
        ("6768-6", "U/L", True),
        ("6768-6", "[iU]/L", False),
        ("10834-0", "g/L", True),
        ("10834-0", "g/dL", False),
        ("QALY", "a", True),
        ("72166-2", "", True),
        ("99999-9", "anything", True),
    ],
)
def test_unit_accepted(code: str, unit: str, expected: bool) -> None:
    assert units.unit_accepted(code, unit) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("5.7", 5.7),
        (" 0 ", 0.0),
        ("-2.5", -2.5),
        ("1e2", 100.0),
        ("42", 42.0),
    ],
)
def test_parse_numeric_valid(raw: str, expected: float) -> None:
    parsed = units.parse_numeric(raw)
    assert parsed is not None
    assert math.isclose(parsed, expected)


@pytest.mark.parametrize(
    "raw",
    ["", "   ", "abc", "5.7%", "1,2", "nan", "NaN", "inf", "-Infinity", "1e309", None],
)
def test_parse_numeric_invalid(raw: object) -> None:
    assert units.parse_numeric(raw) is None  # type: ignore[arg-type]
