"""GLOW's error format: every API error answers {"detail": "<plain-language message>", "code": "<snake_case>"}.

`detail` stays a plain string (the web app shows it as it is); the web app turns `code` into its own Romanian text.

    raise ApiError(404, "not_found", "no run 'x'")
    raise ApiError(429, "too_many_attempts", "too many attempts", retry_after_s=120, headers={"Retry-After": "120"})
"""
from __future__ import annotations

import re

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

CODE = re.compile(r"[a-z][a-z0-9_]*")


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


def install(app: FastAPI) -> None:
    """Answer every ApiError of `app` in GLOW's error format."""
    app.add_exception_handler(ApiError, handle_api_error)
