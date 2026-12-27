"""Fail-closed, serialized query_audit writes with whitelisted metadata only."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Mapping
from pathlib import Path

import duckdb

from app.core.db import connect_write, transaction
from app.core.errors import DatabaseUnavailableError, ValidationError

_RESULTS = frozenset({"allowed", "denied"})
_MAX_FILTER_KEYS = 16
_ACTION_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_CAUSE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_ENDPOINT_RE = re.compile(r"^/[A-Za-z0-9_./-]{1,63}$")
_GROUP_BY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_FILTER_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_DETAIL_KEYS = frozenset({"endpoint", "group_by", "filter_keys", "min_group_size"})
_AUDIT_WRITE_LOCK = threading.Lock()


def _require_pattern(value: object, pattern: re.Pattern[str], label: str) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise ValidationError(f"invalid audit {label}")
    return value


def _validate_endpoint(value: object) -> str:
    return _require_pattern(value, _ENDPOINT_RE, "endpoint")


def _validate_group_by(value: object) -> str:
    return _require_pattern(value, _GROUP_BY_RE, "group_by")


def _validate_filter_keys(value: object) -> list[str]:
    if isinstance(value, (str, bytes)) or not isinstance(
        value, (list, tuple, set, frozenset)
    ):
        raise ValidationError("invalid audit filter_keys")
    keys = [_require_pattern(item, _FILTER_KEY_RE, "filter_key") for item in value]
    if len(keys) > _MAX_FILTER_KEYS:
        raise ValidationError("too many audit filter_keys")
    return sorted(set(keys))


def _validate_min_group_size(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValidationError("invalid audit min_group_size")
    return value


_DETAIL_VALIDATORS: dict[str, Callable[[object], object]] = {
    "endpoint": _validate_endpoint,
    "group_by": _validate_group_by,
    "filter_keys": _validate_filter_keys,
    "min_group_size": _validate_min_group_size,
}


def _sanitize_details(details: Mapping[str, object] | None) -> dict[str, object]:
    if details is None:
        return {}
    if not isinstance(details, Mapping):
        raise ValidationError("invalid audit details")
    if not set(details) <= _DETAIL_KEYS:
        raise ValidationError("unsupported audit detail key")
    return {
        key: _DETAIL_VALIDATORS[key](value) for key, value in details.items()
    }


def _insert_audit(
    db_path: Path,
    action: str,
    result: str,
    cause: str | None,
    details_json: str,
) -> None:
    conn = connect_write(db_path)
    try:
        with transaction(conn):
            conn.execute(
                "INSERT INTO query_audit (action, result, cause, details) "
                "VALUES (?, ?, ?, CAST(? AS JSON))",
                [action, result, cause, details_json],
            )
    except duckdb.Error as exc:
        raise DatabaseUnavailableError("query audit write failed") from exc
    finally:
        conn.close()


def record_query_audit(
    db_path: Path,
    action: str,
    result: str,
    cause: str | None = None,
    details: Mapping[str, object] | None = None,
) -> None:
    """Write one audit decision; raises on invalid metadata or failed write."""
    safe_action = _require_pattern(action, _ACTION_RE, "action")
    if result not in _RESULTS:
        raise ValidationError("invalid audit result")
    safe_cause = None if cause is None else _require_pattern(cause, _CAUSE_RE, "cause")
    safe_details = _sanitize_details(details)
    details_json = json.dumps(safe_details, sort_keys=True, separators=(",", ":"))
    path = Path(db_path)
    if not path.is_file():
        raise DatabaseUnavailableError("database file is not available")
    with _AUDIT_WRITE_LOCK:
        _insert_audit(path, safe_action, result, safe_cause, details_json)
