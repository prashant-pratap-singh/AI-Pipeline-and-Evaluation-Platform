from typing import Any

from pydantic import BaseModel


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class ErrorDetail(BaseModel):
    code: str
    message: str
    correlation_id: str | None
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
