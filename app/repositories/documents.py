from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.pagination import PageParams
from ..models import Document
from .base import BaseRepository


class DocumentRepository(BaseRepository[Document]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Document)

    async def active_copy_status(self, knowledge_base_id: UUID, sha256: str, cutoff: datetime) -> str | None:
        same_file = (Document.knowledge_base_id == knowledge_base_id, Document.sha256 == sha256)
        await self.session.execute(
            update(Document)
            .where(*same_file, Document.storage_status == "pending", Document.created_at < cutoff)
            .values(storage_status="failed")
        )
        return await self.session.scalar(
            select(Document.storage_status).where(*same_file, Document.storage_status.in_(("stored", "pending")))
            .order_by((Document.storage_status == "stored").desc()).limit(1)
        )

    async def list_stored(self, knowledge_base_id: UUID, params: PageParams) -> tuple[list[Document], int]:
        query = select(Document).where(
            Document.knowledge_base_id == knowledge_base_id,
            Document.storage_status == "stored",
            Document.superseded_at.is_(None),
        )
        total = await self.session.scalar(select(func.count()).select_from(query.subquery()))
        rows = await self.session.scalars(
            query.order_by(Document.created_at.desc(), Document.id).offset(params.offset).limit(params.page_size)
        )
        return list(rows), total or 0
