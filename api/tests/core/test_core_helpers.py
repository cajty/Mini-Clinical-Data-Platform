"""Tests for shared core helpers: logging, time, errors."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.core import errors, logging as safe_logging, timeutil
from app.core.rest import app_error_response


class TestSafeLogging:
    def test_sensitive_keys_redacted(self) -> None:
        line = safe_logging.format_safe(
            "row handled",
            patient_id="PAT-123",
            address="10 Main Street",
            rule="invalid_date",
            row=7,
        )
        assert "PAT-123" not in line
        assert "10 Main Street" not in line
        assert "rule='invalid_date'" in line
        assert "row=7" in line
        assert "patient_id='[REDACTED]'" in line

    def test_nested_values_redacted(self) -> None:
        payload = {"patient": {"name": "Jane Doe", "mrn": "M1"}, "count": 3}
        cleaned = safe_logging.sanitize_for_log(payload)
        assert cleaned["patient"] == "[REDACTED]"
        assert cleaned["count"] == 3

    def test_truncates_long_strings(self) -> None:
        cleaned = safe_logging.sanitize_for_log("x" * 300)
        assert cleaned.endswith("...[truncated]")
        assert len(cleaned) == safe_logging.MAX_VALUE_LENGTH + len("...[truncated]")

    def test_get_logger_returns_safe_logger(self) -> None:
        logger = safe_logging.get_logger("app.tests.safe_logger")
        assert isinstance(logger, safe_logging.SafeLogger)


class TestTimeUtil:
    def test_parse_and_format_utc(self) -> None:
        parsed = timeutil.parse_iso8601("2025-01-02T03:04:05+02:00")
        assert parsed.tzinfo == timezone.utc
        assert parsed.hour == 1
        formatted = timeutil.isoformat_utc(datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc))
        assert formatted == "2025-01-02T03:04:05Z"

    def test_parse_z_timestamp_and_now(self) -> None:
        parsed = timeutil.parse_iso8601("2025-01-02T03:04:05Z")
        assert parsed == datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        assert timeutil.now_utc().tzinfo == timezone.utc

    def test_naive_timestamp_refused(self) -> None:
        with pytest.raises(ValueError):
            timeutil.parse_iso8601("2025-01-02T03:04:05")

    def test_parse_iso_date(self) -> None:
        assert timeutil.parse_iso_date(" 2025-01-02 ") == date(2025, 1, 2)

    @pytest.mark.parametrize("value", ["20250102", "2025-2-3", "2023-02-29", "", 20250102])
    def test_parse_iso_date_refuses_bad_values(self, value: object) -> None:
        with pytest.raises(ValueError):
            timeutil.parse_iso_date(value)  # type: ignore[arg-type]


class TestErrors:
    def test_error_cause_and_status(self) -> None:
        exc = errors.PrivacyRefusalError("group too small")
        assert exc.status_code == 403
        assert exc.cause == "k_anonymity"
        response = app_error_response(exc)
        assert response.status_code == 403
        assert b"k_anonymity" in response.body

    @pytest.mark.parametrize(
        ("cls", "status", "cause"),
        [
            (errors.ValidationError, 422, "validation"),
            (errors.DatabaseUnavailableError, 503, "database_unavailable"),
        ],
    )
    def test_typed_errors(self, cls: type[errors.AppError], status: int, cause: str) -> None:
        exc = cls("safe detail")
        assert exc.status_code == status
        assert exc.cause == cause
        assert exc.detail == "safe detail"

    def test_defaults_and_override(self) -> None:
        default = errors.AppError()
        assert default.status_code == 500
        assert default.cause == "internal"
        assert default.detail == "AppError"
        custom = errors.AppError("nope", status_code=400, cause="bad_request")
        assert custom.status_code == 400
        assert custom.cause == "bad_request"

    def test_error_response_body_and_headers(self) -> None:
        response = errors.error_response(418, "teapot", cause="test", headers={"X-Test": "1"})
        assert response.status_code == 418
        assert response.headers["x-test"] == "1"
        assert response.body == b'{"detail":"teapot","cause":"test"}'
