from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.pagination import PageParams
from ..models import KnowledgeBase, User
from .base import BaseRepository


class KnowledgeBaseRepository(BaseRepository[KnowledgeBase]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, KnowledgeBase)

    async def get_for_update(self, knowledge_base_id: UUID) -> KnowledgeBase | None:
        return await self.session.scalar(
            select(KnowledgeBase).where(KnowledgeBase.id == knowledge_base_id).with_for_update()
        )

    def visible_query(self, user: User):
        query = select(KnowledgeBase).where(KnowledgeBase.is_active.is_(True))
        if not user.is_admin:
            query = query.where(or_(
                KnowledgeBase.department_id.is_(None),
                KnowledgeBase.department_id == user.department_id,
            ))
        return query

    async def list_visible(self, user: User, params: PageParams) -> tuple[list[KnowledgeBase], int]:
        scoped = self.visible_query(user)
        total = await self.session.scalar(select(func.count()).select_from(scoped.subquery()))
        rows = await self.session.scalars(
            scoped.order_by(KnowledgeBase.name, KnowledgeBase.id).offset(params.offset).limit(params.page_size)
        )
        return list(rows), total or 0

    async def get_visible(self, user: User, knowledge_base_id: UUID) -> KnowledgeBase | None:
        return await self.session.scalar(
            self.visible_query(user).where(KnowledgeBase.id == knowledge_base_id)
        )
