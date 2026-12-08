from fastapi import FastAPI

from .logging import RequestLoggingMiddleware


def register_middleware(app: FastAPI) -> None:
    app.add_middleware(RequestLoggingMiddleware)
