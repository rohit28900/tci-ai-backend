import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..api.errors import ErrorCode, error_response
from .telemetry import HTTP_DURATION, correlation_id


root_logger = logging.getLogger("tci")
current_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


def get_logger(name: str) -> logging.Logger:
    return root_logger.getChild(name)


logger = get_logger(__name__)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        request_id = current_request_id.get()
        return json.dumps(
            {
                "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
                "severity": record.levelname,
                "event": record.getMessage(),
                "service": "tci-api",
                **({"request_id": request_id} if request_id else {}),
                **getattr(record, "event_fields", {}),
            }
        )


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root_logger.handlers = [handler]
    root_logger.setLevel(level)
    root_logger.propagate = False


class RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        request_context = current_request_id.set(request_id)
        telemetry_context = correlation_id.set(request_id)
        started_at = perf_counter()
        status = 500
        response_started = False
        method = scope["method"]
        if method not in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}:
            method = "OTHER"

        async def send_with_request_id(message: Message) -> None:
            nonlocal response_started, status

            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception as exc:
            logger.error(
                "request_failed",
                extra={"event_fields": {"request_id": request_id, "exception": type(exc).__name__}},
            )
            if response_started:
                # Abort an incomplete response while omitting the original exception from server logs.
                raise RuntimeError("Response interrupted") from None
            response = error_response(
                scope, 500, ErrorCode.INTERNAL_ERROR, "The request could not be completed."
            )
            await response(scope, receive, send_with_request_id)
        finally:
            route = scope.get("route")
            route_path = getattr(route, "path", "unmatched")
            if route_path != "/metrics":
                HTTP_DURATION.labels(route_path, method, str(status)).observe(perf_counter() - started_at)
            correlation_id.reset(telemetry_context)
            logger.log(
                logging.WARNING if status >= 500 else logging.INFO,
                "request_completed",
                extra={
                    "event_fields": {
                        "request_id": request_id,
                        "method": method,
                        "route": getattr(route, "path", None),
                        "status": status,
                        "duration_ms": round((perf_counter() - started_at) * 1000, 2),
                    }
                },
            )
            current_request_id.reset(request_context)
