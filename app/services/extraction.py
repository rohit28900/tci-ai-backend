from time import perf_counter
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from sqlalchemy.ext.asyncio import async_sessionmaker

from ..core.logging import get_logger
from ..core.telemetry import INGESTION_DURATION
from ..models import Document
from ..repositories.documents import DocumentRepository
from ..repositories.extraction import MAX_ATTEMPTS, claim, get_claim, replace_chunks
from ..repositories.knowledge_bases import KnowledgeBaseRepository
from ..storage.objects import ObjectStore, ObjectStorageUnavailable
from .documents import MAX_FILE_BYTES
from .pdf_text import ExtractionError, read_pdf_pages

logger = get_logger(__name__)
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150
MAX_TEXT_CHARS = 1_000_000


def chunk_text(content: str) -> list[str]:
    chunks = []
    step = CHUNK_SIZE - CHUNK_OVERLAP
    for offset in range(0, len(content), step):
        chunks.append(content[offset:offset + CHUNK_SIZE])
        if offset + CHUNK_SIZE >= len(content):
            break
    return chunks


async def extract_chunks(document: Document, data: bytes) -> list[tuple[int | None, str]]:
    if len(data) != document.size_bytes or sha256(data).hexdigest() != document.sha256:
        raise ExtractionError("object_integrity_failed")
    if document.media_type == "application/pdf":
        pages = [(number, page.strip()) for number, page in enumerate(await read_pdf_pages(data), 1)]
    else:
        try:
            content = data.decode("utf-8").strip()
        except UnicodeDecodeError:
            raise ExtractionError("invalid_document_text") from None
        pages = [(None, content)]
    if not any(page for _, page in pages) or any("\0" in page for _, page in pages):
        raise ExtractionError("invalid_document_text")
    if sum(len(page) for _, page in pages) > MAX_TEXT_CHARS:
        raise ExtractionError("document_text_too_large")
    return [(number, chunk) for number, page in pages for chunk in chunk_text(page)]


async def process_one(sessions: async_sessionmaker, store: ObjectStore) -> bool:
    started = perf_counter()
    async with sessions.begin() as session:
        job = await claim(session, datetime.now(UTC))
        if job is None:
            return False
        job_id, document_id, attempt = job.id, job.document_id, job.attempt_count
        request_id = job.request_id
        document = await DocumentRepository(session).get_by_id(document_id)

    chunks = []
    error = None
    try:
        if document is None or document.storage_status != "stored":
            raise ExtractionError("document_unavailable")
        if document.media_type not in {"text/plain", "text/markdown", "application/pdf"}:
            raise ExtractionError("unsupported_extraction_format")
        chunks = await extract_chunks(document, await store.read(document.object_key, MAX_FILE_BYTES))
    except ExtractionError as exc:
        error = str(exc)
    except ObjectStorageUnavailable:
        error = "object_storage_unavailable"

    async with sessions.begin() as session:
        job = await get_claim(session, job_id, attempt)
        if job is None:
            return True
        base = None
        if document is not None:
            base = await KnowledgeBaseRepository(session).get_for_update(document.knowledge_base_id)
        if base is None or not base.is_active:
            job.status = "cancelled"
            job.error_code = "knowledge_base_unavailable"
        elif error == "object_storage_unavailable" and attempt < MAX_ATTEMPTS:
            # A short recovery lease prevents a hot retry loop while storage is down.
            job.lease_until = datetime.now(UTC) + timedelta(seconds=15)
            job.error_code = error
        elif error:
            job.status = "failed"
            job.error_code = error
        else:
            await replace_chunks(session, document_id, chunks)
            job.status = "extracted"
            job.attempt_count = 0
        if job.status != "processing":
            job.lease_until = None
        status, code = job.status, job.error_code
    INGESTION_DURATION.labels("extraction", status).observe(perf_counter() - started)
    logger.info("ingestion_attempt_completed", extra={"event_fields": {
        "job_id": str(job_id), "request_id": request_id, "attempt": attempt, "status": status, "code": code,
    }})
    return True
