from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Document, DocumentChunk, IngestionJob
from ..storage.vectors import VectorMatch


async def find_ready_chunks(
    session: AsyncSession, knowledge_base_ids: list[UUID], matches: list[VectorMatch],
) -> dict[tuple[UUID, int], tuple[str, str, int | None]]:
    if not matches:
        return {}
    keys = [(match.document_id, match.ordinal) for match in matches]
    rows = await session.execute(
        select(Document.id, DocumentChunk.ordinal, Document.filename, DocumentChunk.content, DocumentChunk.page_number)
        .join(DocumentChunk, DocumentChunk.document_id == Document.id)
        .join(IngestionJob, IngestionJob.document_id == Document.id)
        .where(
            Document.knowledge_base_id.in_(knowledge_base_ids),
            Document.storage_status == "stored",
            Document.superseded_at.is_(None),
            IngestionJob.status == "ready",
            tuple_(Document.id, DocumentChunk.ordinal).in_(keys),
        )
    )
    return {(document_id, ordinal): (filename, content, page_number) for document_id, ordinal, filename, content, page_number in rows}
