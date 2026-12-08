from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.pagination import PageParams
from ..models import Conversation, ConversationTurn
from .base import BaseRepository


class ConversationRepository(BaseRepository[Conversation]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Conversation)

    async def get_owned(
        self, conversation_id: UUID, user_id: UUID, knowledge_base_id: UUID | None, *, department_id: UUID | None = None, lock: bool = False
    ) -> Conversation | None:
        query = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.knowledge_base_id == knowledge_base_id,
            Conversation.department_id == department_id,
        ).execution_options(populate_existing=True)
        return await self.session.scalar(query.with_for_update() if lock else query)

    async def list_owned(
        self, user_id: UUID, knowledge_base_id: UUID | None, page: PageParams, *, department_id: UUID | None = None
    ) -> tuple[list[Conversation], int]:
        query = select(Conversation).where(
            Conversation.user_id == user_id, Conversation.knowledge_base_id == knowledge_base_id,
            Conversation.department_id == department_id,
        )
        total = await self.session.scalar(select(func.count()).select_from(query.subquery()))
        items = await self.session.scalars(
            query.order_by(Conversation.created_at.desc(), Conversation.id).offset(page.offset).limit(page.page_size)
        )
        return list(items), total or 0

    async def recent_questions(self, conversation_id: UUID, limit: int) -> list[str]:
        return list(await self.session.scalars(
            select(ConversationTurn.question).where(ConversationTurn.conversation_id == conversation_id)
            .order_by(ConversationTurn.ordinal.desc()).limit(limit)
        ))

    async def turns(self, conversation_id: UUID, page: PageParams) -> list[ConversationTurn]:
        return list(await self.session.scalars(
            select(ConversationTurn).where(ConversationTurn.conversation_id == conversation_id)
            .order_by(ConversationTurn.ordinal).offset(page.offset).limit(page.page_size)
        ))
