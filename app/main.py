from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker

from .api.errors import register_exception_handlers
from .controllers.admin import router as admin_router
from .controllers.answers import router as answers_router
from .controllers.auth import router as auth_router
from .controllers.conversations import department_router
from .controllers.conversations import router as conversations_router
from .controllers.departments import router as departments_router
from .controllers.documents import router as documents_router
from .controllers.health import router as health_router
from .controllers.ingestion import router as ingestion_router
from .controllers.knowledge_bases import router as knowledge_bases_router
from .controllers.search import router as search_router
from .core.config import Settings
from .database.engine import build_engine
from .core.logging import configure_logging
from .core.middleware import register_middleware
from .models import Base
from .storage.chat import ChatProvider
from .storage.malware import ClamAVScanner
from .storage.objects import ObjectStore
from .storage.vectors import VectorIndex
from .core.telemetry import configure_tracing, shutdown_tracing
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.responses import Response


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()
    expose_docs = settings.app_env in {"development", "test"}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        engine = build_engine(settings)
        app.state.engine = engine
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        app.state.object_store = None
        app.state.upload_scan_required = settings.upload_scan_required or settings.app_env == "production"
        app.state.upload_scanner = (
            ClamAVScanner(settings.clamav_host, settings.clamav_port) if settings.clamav_host else None
        )
        app.state.vector_index = None
        app.state.chat_provider = None
        model_client = None
        try:
            configure_tracing(settings)
            if settings.embedding_base_url or settings.chat_base_url:
                model_client = httpx.AsyncClient(timeout=15, trust_env=False)
                if settings.embedding_base_url:
                    app.state.vector_index = VectorIndex(settings, model_client, app.state.sessions)
                if settings.chat_base_url:
                    app.state.chat_provider = ChatProvider(settings, model_client)
            if settings.object_store_endpoint:
                app.state.object_store = ObjectStore(settings)
            if settings.db_auto_create_tables:
                async with engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
            yield
        finally:
            shutdown_tracing()
            if app.state.object_store is not None:
                app.state.object_store.close()
            if model_client is not None:
                await model_client.aclose()
            await engine.dispose()

    app = FastAPI(
        title="TCI Enterprise AI API",
        version="0.1.0",
        docs_url="/docs" if expose_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if expose_docs else None,
        lifespan=lifespan,
    )
    if settings.metrics_enabled:
        @app.get("/metrics", include_in_schema=False)
        def metrics() -> Response:
            return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    register_middleware(app)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(departments_router)
    app.include_router(admin_router)
    app.include_router(knowledge_bases_router)
    app.include_router(documents_router)
    app.include_router(ingestion_router)
    app.include_router(search_router)
    app.include_router(answers_router)
    app.include_router(conversations_router)
    app.include_router(department_router)
    return app
