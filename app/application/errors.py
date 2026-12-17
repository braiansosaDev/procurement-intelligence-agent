"""Application errors. Messages are user-facing (Spanish); ``code`` is the public error code."""

from typing import Any, ClassVar


class ApplicationError(Exception):
    http_status: ClassVar[int] = 400

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details: dict[str, Any] = details or {}


class NotFoundError(ApplicationError):
    http_status = 404


class ConflictError(ApplicationError):
    http_status = 409


class ForbiddenError(ApplicationError):
    http_status = 403


class UnauthenticatedError(ApplicationError):
    http_status = 401
