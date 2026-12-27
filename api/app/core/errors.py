"""AppError types (HTTP status + cause) and single HTTP error response builder."""

from __future__ import annotations

from fastapi.responses import JSONResponse


class AppError(Exception):
    status_code = 500
    cause = "internal"

    def __init__(
        self,
        detail: str = "",
        *,
        status_code: int | None = None,
        cause: str | None = None,
    ):
        self.detail = detail or self.__class__.__name__
        if status_code is not None:
            self.status_code = status_code
        if cause is not None:
            self.cause = cause
        super().__init__(self.detail)


class ValidationError(AppError):
    status_code = 422
    cause = "validation"


class PrivacyRefusalError(AppError):
    """Query refused to protect small groups (e.g. count under k)."""

    status_code = 403
    cause = "k_anonymity"


class DatabaseUnavailableError(AppError):
    """Database file is missing, busy, or cannot be opened."""

    status_code = 503
    cause = "database_unavailable"


def error_response(
    status_code: int,
    detail: str,
    *,
    cause: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, str] = {"detail": detail}
    if cause is not None:
        body["cause"] = cause
    return JSONResponse(body, status_code=status_code, headers=headers)


def app_error_response(exc: AppError) -> JSONResponse:
    return error_response(exc.status_code, exc.detail, cause=exc.cause)
