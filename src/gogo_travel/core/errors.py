"""Unified error codes, application exceptions and exception handlers."""

from __future__ import annotations

from enum import IntEnum
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from gogo_travel.core.context import get_request_id
from gogo_travel.core.logging import get_logger

logger = get_logger(__name__)


class ErrorCode(IntEnum):
    OK = 0
    BAD_REQUEST = 40000
    UNAUTHORIZED = 40100
    FORBIDDEN = 40300
    NOT_FOUND = 40400
    CONFLICT = 40900
    VALIDATION = 42200
    RATE_LIMITED = 42900
    INTERNAL = 50000
    UPSTREAM = 50200


class AppError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode | int = ErrorCode.BAD_REQUEST,
        status_code: int = 400,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = int(code)
        self.status_code = status_code
        self.details = details

    @classmethod
    def bad_request(cls, message: str, details: Any = None) -> AppError:
        return cls(message, code=ErrorCode.BAD_REQUEST, status_code=400, details=details)

    @classmethod
    def unauthorized(cls, message: str = "未登录或登录已过期") -> AppError:
        return cls(message, code=ErrorCode.UNAUTHORIZED, status_code=401)

    @classmethod
    def forbidden(cls, message: str = "无权访问该资源") -> AppError:
        return cls(message, code=ErrorCode.FORBIDDEN, status_code=403)

    @classmethod
    def not_found(cls, message: str = "资源不存在") -> AppError:
        return cls(message, code=ErrorCode.NOT_FOUND, status_code=404)

    @classmethod
    def conflict(cls, message: str) -> AppError:
        return cls(message, code=ErrorCode.CONFLICT, status_code=409)

    @classmethod
    def validation(cls, message: str, details: Any = None) -> AppError:
        return cls(message, code=ErrorCode.VALIDATION, status_code=422, details=details)

    @classmethod
    def rate_limited(cls, message: str = "请求过于频繁") -> AppError:
        return cls(message, code=ErrorCode.RATE_LIMITED, status_code=429)


def error_payload(code: int, message: str, details: Any = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "code": code,
        "message": message,
        "data": details,
        "request_id": get_request_id(),
    }
    return payload


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=error_payload(exc.code, exc.message, exc.details))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"loc": list(e.get("loc", [])), "msg": e.get("msg", ""), "type": e.get("type", "")} for e in exc.errors()
        ]
        return JSONResponse(status_code=422, content=error_payload(ErrorCode.VALIDATION, "参数校验失败", details))

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code_map = {
            400: ErrorCode.BAD_REQUEST,
            401: ErrorCode.UNAUTHORIZED,
            403: ErrorCode.FORBIDDEN,
            404: ErrorCode.NOT_FOUND,
            409: ErrorCode.CONFLICT,
            429: ErrorCode.RATE_LIMITED,
        }
        code = code_map.get(exc.status_code, ErrorCode.BAD_REQUEST if exc.status_code < 500 else ErrorCode.INTERNAL)
        return JSONResponse(status_code=exc.status_code, content=error_payload(code, str(exc.detail)))

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error", error=str(exc))
        return JSONResponse(status_code=500, content=error_payload(ErrorCode.INTERNAL, "服务内部错误"))
