from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import DocumentChunk, IngestionJob

MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=5)


async def claim(session: AsyncSession, now: datetime, *, queued: str = "queued", running: str = "processing") -> IngestionJob | None:
    job = await session.scalar(
        select(IngestionJob)
        .where(or_(
            IngestionJob.status == queued,
            (IngestionJob.status == running) & (IngestionJob.lease_until <= now),
        ))
        .order_by(IngestionJob.created_at, IngestionJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        return None
    if job.attempt_count >= MAX_ATTEMPTS:
        job.status = "failed"
        job.error_code = "lease_expired"
        job.lease_until = None
        return None
    job.attempt_count += 1
    job.lease_until = now + LEASE
    job.status = running
    job.error_code = None
    return job


async def get_claim(session: AsyncSession, job_id: UUID, attempt: int, *, running: str = "processing") -> IngestionJob | None:
    return await session.scalar(
        select(IngestionJob).where(
            IngestionJob.id == job_id, IngestionJob.status == running,
            IngestionJob.attempt_count == attempt,
        ).with_for_update()
    )


async def replace_chunks(session: AsyncSession, document_id: UUID, chunks: list[tuple[int | None, str]]) -> None:
    await session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
    session.add_all(
        DocumentChunk(document_id=document_id, ordinal=ordinal, content=content, page_number=page_number)
        for ordinal, (page_number, content) in enumerate(chunks)
    )
