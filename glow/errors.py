"""GLOW's error format: every API error answers {"detail": "<plain-language message>", "code": "<snake_case>"}.

`detail` stays a plain string (the web app shows it as it is); the web app turns `code` into its own Romanian text.
Errors FastAPI raises itself get the same format: a request it cannot read is 400 invalid_request, an unknown route
404 not_found, a wrong method 405 method_not_allowed, and a bug 500 internal_error.

    raise ApiError(404, "not_found", "no run 'x'")
    raise ApiError(429, "too_many_attempts", "too many attempts", retry_after_s=120, headers={"Retry-After": "120"})
"""
from __future__ import annotations

import logging
import re
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

CODE = re.compile(r"[a-z][a-z0-9_]*")
logger = logging.getLogger("glow.errors")


class ApiError(Exception):
    """An error the API answers with: HTTP status, a snake_case code, a plain-language detail.

    Extra keyword arguments become extra fields of the body (they never replace detail or code); `headers` are sent
    with the response."""

    def __init__(self, status: int, code: str, detail: str, *, headers: dict[str, str] | None = None, **extra):
        if not CODE.fullmatch(code):
            raise ValueError(f"error code '{code}' is not snake_case")
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.headers = headers or {}
        self.extra = extra


async def handle_api_error(request: Request, error: ApiError) -> JSONResponse:
    """The response for an ApiError raised anywhere in an endpoint."""
    body = {**error.extra, "detail": error.detail, "code": error.code}
    return JSONResponse(body, status_code=error.status, headers=error.headers)


def _answer(status: int, code: str, detail: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"detail": detail, "code": code}, status_code=status, headers=headers)


async def handle_invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
    """A request FastAPI cannot read (a missing parameter, a wrong type): 400, its first problem as plain text."""
    first = next(iter(error.errors()), {})
    where = ".".join(str(part) for part in first.get("loc", ()))  # e.g. query.name
    message = first.get("msg", "the request is not valid")
    return _answer(400, "invalid_request", f"{where}: {message}" if where else message)


def code_for_status(status: int) -> str:
    """The snake_case of the HTTP reason phrase: 404 not_found, 405 method_not_allowed, 503 service_unavailable."""
    try:
        phrase = HTTPStatus(status).phrase
    except ValueError:
        return "http_error"
    return re.sub(r"[^a-z0-9]+", "_", phrase.lower()).strip("_")


async def handle_http_exception(request: Request, error: HTTPException) -> JSONResponse:
    """Errors Starlette raises itself, such as an unknown route or a wrong method."""
    detail = error.detail if isinstance(error.detail, str) else str(error.detail)
    return _answer(error.status_code, code_for_status(error.status_code), detail, error.headers)


async def handle_unexpected(request: Request, error: Exception) -> JSONResponse:
    """A bug: 500 with a generic text, so nothing internal reaches the browser. The traceback goes to the log."""
    logger.error("unhandled error in %s %s", request.method, request.url.path, exc_info=error)
    return _answer(500, "internal_error", "something went wrong on the GLOW server")


def install(app: FastAPI) -> None:
    """Answer every error of `app` in GLOW's error format."""
    app.add_exception_handler(ApiError, handle_api_error)
    app.add_exception_handler(RequestValidationError, handle_invalid_request)
    app.add_exception_handler(HTTPException, handle_http_exception)
    app.add_exception_handler(Exception, handle_unexpected)
