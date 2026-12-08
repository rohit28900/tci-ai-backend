from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import IngestionJob
from .base import BaseRepository


class IngestionRepository(BaseRepository[IngestionJob]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, IngestionJob)

    async def find_for_document(self, document_id: UUID) -> IngestionJob | None:
        return await self.session.scalar(select(IngestionJob).where(IngestionJob.document_id == document_id))
