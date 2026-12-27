"""Date parsing, age boundary, and date-shift rules."""

from __future__ import annotations

from datetime import date

import pytest

from app.normalization import dates


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2020-02-29", date(2020, 2, 29)),
        (" 2020-01-02 ", date(2020, 1, 2)),
        ("2020-01-02T23:59:59Z", date(2020, 1, 2)),
        ("2020-01-02T23:30:00-05:00", date(2020, 1, 3)),
        ("2020-01-02T00:30:00+02:00", date(2020, 1, 1)),
    ],
)
def test_parse_event_date(raw: str, expected: date) -> None:
    assert dates.parse_event_date(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "2020-01-02T03:04:05",
        "2023-02-29",
        "2020-02-30",
        "2020-1-2",
        "01/02/2020",
        "2020-01-02T03:04:05Zjunk",
        "2020-01-02 garbage",
        "2020-13-01",
        None,
    ],
)
def test_parse_event_date_refuses_invalid(raw: object) -> None:
    with pytest.raises(ValueError):
        dates.parse_event_date(raw)  # type: ignore[arg-type]


def test_age_on_boundaries() -> None:
    assert dates.age_on(date(1980, 1, 2), date(1980, 1, 2)) == 0
    assert dates.age_on(date(1980, 1, 2), date(1998, 1, 1)) == 17
    assert dates.age_on(date(1980, 1, 2), date(1998, 1, 2)) == 18


def test_age_on_leap_day_birth() -> None:
    assert dates.age_on(date(2000, 2, 29), date(2018, 2, 28)) == 17
    assert dates.age_on(date(2000, 2, 29), date(2018, 3, 1)) == 18


def test_age_on_birth_after_day_refused() -> None:
    with pytest.raises(ValueError):
        dates.age_on(date(2000, 1, 2), date(2000, 1, 1))


def test_is_at_least_age() -> None:
    birth = date(1980, 1, 2)
    assert dates.is_at_least_age(birth, date(1998, 1, 1)) is False
    assert dates.is_at_least_age(birth, date(1998, 1, 2)) is True
    assert dates.is_at_least_age(birth, date(2001, 1, 2), years=21) is True
    assert dates.is_at_least_age(date(2000, 1, 1), date(1999, 12, 31)) is False
    with pytest.raises(ValueError):
        dates.is_at_least_age(birth, date(1998, 1, 2), years=-1)


def test_shift_date_preserves_intervals() -> None:
    first = date(2020, 2, 28)
    second = date(2020, 3, 2)
    assert dates.shift_date(first, 1) == date(2020, 2, 29)
    assert dates.shift_date(first, 2) == date(2020, 3, 1)
    assert dates.shift_date(first, -10) == date(2020, 2, 18)
    offset = 123
    assert dates.shift_date(second, offset) - dates.shift_date(first, offset) == second - first
