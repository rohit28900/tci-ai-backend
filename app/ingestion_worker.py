"""Run the PostgreSQL-backed document extraction worker."""

import asyncio

import httpx
from prometheus_client import start_http_server

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker

from .core.config import Settings
from .core.telemetry import configure_tracing, shutdown_tracing
from .core.logging import configure_logging, get_logger
from .database.engine import build_engine
from .services.extraction import process_one
from .services.indexing import index_one
from .storage.vectors import VectorIndex
from .storage.objects import ObjectStore

logger = get_logger(__name__)


async def run() -> None:
    settings = Settings()
    configure_logging(settings.log_level)
    if not settings.object_store_endpoint:
        raise SystemExit("Worker requires object storage configuration.")
    store = ObjectStore(settings)
    engine = build_engine(settings)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    client = httpx.AsyncClient(timeout=30, trust_env=False)
    index = VectorIndex(settings, client, sessions) if settings.embedding_base_url else None
    metrics_server = None
    try:
        if settings.worker_metrics_port:
            metrics_server, _ = start_http_server(settings.worker_metrics_port)
        configure_tracing(settings)
        while True:
            try:
                processed = await process_one(sessions, store)
                if index is not None:
                    processed = await index_one(sessions, index) or processed
            except SQLAlchemyError as exc:
                logger.warning("ingestion_database_unavailable", extra={"event_fields": {
                    "exception": type(exc).__name__,
                }})
                processed = False
            if not processed:
                await asyncio.sleep(2)
    finally:
        if metrics_server:
            metrics_server.shutdown()
            metrics_server.server_close()
        shutdown_tracing()
        await client.aclose()
        await engine.dispose()
        store.close()


if __name__ == "__main__":
    asyncio.run(run())
