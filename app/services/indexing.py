from time import perf_counter
import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from ..core.logging import get_logger
from ..core.telemetry import INGESTION_DURATION, correlation_id
from ..models import DocumentChunk
from ..repositories.documents import DocumentRepository
from ..repositories.extraction import MAX_ATTEMPTS, claim, get_claim
from ..repositories.knowledge_bases import KnowledgeBaseRepository
from ..storage.vectors import VectorIndex, VectorIndexUnavailable

logger = get_logger(__name__)


async def index_one(sessions: async_sessionmaker, index: VectorIndex) -> bool:
    started = perf_counter()
    async with sessions.begin() as session:
        job = await claim(session, datetime.now(UTC), queued="extracted", running="indexing")
        if job is None:
            return False
        job_id, document_id, attempt, request_id = job.id, job.document_id, job.attempt_count, job.request_id
        document = await DocumentRepository(session).get_by_id(document_id)
        base_id = document.knowledge_base_id
        base = await KnowledgeBaseRepository(session).get_by_id(base_id)
        if base is None or not base.is_active:
            job.status = "cancelled"
            job.error_code = "knowledge_base_unavailable"
            job.lease_until = None
            return True
        chunks = list((await session.execute(
            select(DocumentChunk.ordinal, DocumentChunk.content)
            .where(DocumentChunk.document_id == document_id).order_by(DocumentChunk.ordinal)
        )).tuples())

    error = None
    if not chunks:
        error = "document_chunks_missing"
    else:
        context = correlation_id.set(request_id)
        try:
            async with asyncio.timeout(240):
                await index.index(document_id, chunks)
        except (VectorIndexUnavailable, TimeoutError):
            error = "vector_index_unavailable"
        finally:
            correlation_id.reset(context)

    async with sessions.begin() as session:
        job = await get_claim(session, job_id, attempt, running="indexing")
        if job is None:
            return True
        base = await KnowledgeBaseRepository(session).get_for_update(base_id)
        job.error_code = error
        job.lease_until = None
        if base is None or not base.is_active:
            job.status = "cancelled"
            job.error_code = "knowledge_base_unavailable"
        elif error == "vector_index_unavailable" and attempt < MAX_ATTEMPTS:
            job.lease_until = datetime.now(UTC) + timedelta(seconds=15)
        elif error:
            job.status = "failed"
        else:
            job.status = "ready"
        status, code = job.status, job.error_code
    INGESTION_DURATION.labels("indexing", status).observe(perf_counter() - started)
    logger.info("indexing_attempt_completed", extra={"event_fields": {
        "job_id": str(job_id), "request_id": request_id, "attempt": attempt, "status": status, "code": code,
    }})
    return True
