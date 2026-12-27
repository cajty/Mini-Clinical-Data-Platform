"""Pure date parsing, age, and date-shift rules."""

from __future__ import annotations

from datetime import date, timedelta

from app.core.timeutil import parse_iso8601, parse_iso_date


def parse_event_date(value: str) -> date:
    """Parse date-only YYYY-MM-DD or an aware ISO-8601 timestamp to a UTC date.

    Blank, naive timestamps, impossible dates, and non-ISO text raise ValueError.
    """
    if not isinstance(value, str):
        raise ValueError("date must be text")
    text = value.strip()
    if not text:
        raise ValueError("date is blank")
    if ":" not in text:
        return parse_iso_date(text)
    return parse_iso8601(text).date()


def age_on(birth_date: date, day: date) -> int:
    """Return completed years of age on ``day``; birth after day is refused."""
    if birth_date > day:
        raise ValueError("birth date is after day")
    had_birthday = (day.month, day.day) >= (birth_date.month, birth_date.day)
    return day.year - birth_date.year - (0 if had_birthday else 1)


def is_at_least_age(birth_date: date, day: date, years: int = 18) -> bool:
    """True when the person has completed at least ``years`` on ``day``."""
    if years < 0:
        raise ValueError("years must not be negative")
    if birth_date > day:
        return False
    return age_on(birth_date, day) >= years


def shift_date(value: date, offset_days: int) -> date:
    """Shift a calendar date by a fixed day offset."""
    return value + timedelta(days=offset_days)
