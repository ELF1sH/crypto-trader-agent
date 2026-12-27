"""Every error has the same shape."""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from exchange.api.schemas import ErrorBody, ErrorOut
from exchange.services.errors import ServiceError

log = logging.getLogger(__name__)

STATUS_CODES = {
    "invalid_api_key": 401,
    "admin_required": 403,
    "not_found": 404,
    "order_already_final": 409,
    "account_not_empty": 409,
    "account_closed": 409,
    "name_taken": 409,
    "invalid_request": 422,
    "prices_stale": 503,
}


def _answer(status: int, code: str, message: str, details: dict[str, Any]) -> JSONResponse:
    body = ErrorOut(error=ErrorBody(code=code, message=message, details=details))
    headers = {"WWW-Authenticate": "APIKey"} if status == 401 else None
    return JSONResponse(body.model_dump(mode="json"), status, headers=headers)


async def _service_error(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ServiceError)  # noqa: S101 - registered for this type only
    return _answer(STATUS_CODES[error.code], error.code, error.message, error.details)


async def _validation_error(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)  # noqa: S101
    # The sent values are left out, because they could be secret.
    problems = [
        {"field": ".".join(str(part) for part in problem["loc"][1:]), "message": problem["msg"]}
        for problem in error.errors()
    ]
    return _answer(422, "invalid_request", "The request is not valid.", {"problems": problems})


async def _http_error(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, HTTPException)  # noqa: S101
    code = "not_found" if error.status_code == 404 else "http_error"
    return _answer(error.status_code, code, str(error.detail), {})


async def _unexpected_error(_request: Request, error: Exception) -> JSONResponse:
    log.error("request failed", exc_info=error)
    return _answer(500, "internal_error", "Something went wrong on the server.", {})


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ServiceError, _service_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(Exception, _unexpected_error)


def describe(*codes: str) -> dict[int | str, dict[str, Any]]:
    """The possible errors of an endpoint, for Swagger."""
    found: dict[int | str, dict[str, Any]] = {}
    for code in codes:
        status = STATUS_CODES[code]
        before = found.get(status, {}).get("description")
        found[status] = {
            "model": ErrorOut,
            "description": f"{before}, `{code}`" if before else f"`{code}`",
        }
    return found
