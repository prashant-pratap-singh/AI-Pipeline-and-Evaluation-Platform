"""Correlation-ID and access-log middleware (pure ASGI to keep contextvars intact)."""

import logging
import time
import uuid

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_body
from app.core.logging import correlation_id_var

logger = logging.getLogger("app.access")
HEADER = "x-correlation-id"


class CorrelationIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope["headers"]).get(HEADER.encode(), b"").decode()
        # Accept caller-supplied IDs only if they are short and benign.
        cid = incoming if 0 < len(incoming) <= 64 and incoming.isascii() else uuid.uuid4().hex
        token = correlation_id_var.set(cid)
        start = time.perf_counter()
        status = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[HEADER] = cid
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            logger.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                },
            )
            correlation_id_var.reset(token)


class UnhandledErrorMiddleware:
    """Turn unexpected exceptions into the standard 500 envelope.

    Starlette runs a handler registered for `Exception` outside all other middleware, where the
    correlation ID and CORS headers are already gone. This one must be the innermost instead.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception:
            # Logged with traceback server-side; the client never sees internals.
            logger.exception("unhandled_exception")
            if started:
                raise  # too late to change the response; let the server drop the connection
            body = error_body("internal_error", "An unexpected error occurred")
            await JSONResponse(body, status_code=500)(scope, receive, send)
