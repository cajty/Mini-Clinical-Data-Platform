"""UTC clock and ISO-8601 date/time helpers."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def isoformat_utc(value: datetime | None = None) -> str:
    dt = now_utc() if value is None else value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_iso8601(value: str) -> datetime:
    """Parse an ISO-8601 timestamp with timezone (Z accepted), return UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("empty timestamp")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt.astimezone(timezone.utc)


def parse_iso_date(value: str) -> date:
    """Parse an exact YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        raise ValueError("date must be text")
    text = value.strip()
    if not _DATE_ONLY_RE.fullmatch(text):
        raise ValueError("date must be YYYY-MM-DD")
    return date.fromisoformat(text)
