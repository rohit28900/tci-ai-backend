from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ..core.pagination import Page, PageParams
from ..models import Conversation, ConversationTurn
from ..repositories.base import BaseRepository
from ..repositories.conversations import ConversationRepository
from ..schemas.answer import AnswerRequest
from ..schemas.conversation import ConversationCreate, ConversationResponse, TurnResponse
from ..storage.chat import ChatProvider
from ..storage.vectors import VectorIndex
from .answers import answer_question
from .auth import current_user
from .knowledge_bases import KnowledgeBaseNotFound
from .conversation_context import OLDER_QUESTION_COUNT, RECENT_QUESTION_COUNT, build_context
from .search import require_visible_base


class ConversationNotFound(Exception):
    pass


class ConversationChanged(Exception):
    pass


async def conversation_scope(session: AsyncSession, token: str, base_id: UUID | None) -> tuple[UUID, UUID | None]:
    if base_id is not None:
        user = await require_visible_base(session, token, base_id)
        return user.id, None
    user = await current_user(session, token)
    if user.department_id is None:
        raise KnowledgeBaseNotFound
    return user.id, user.department_id


async def owned(
    session: AsyncSession, token: str, base_id: UUID | None, conversation_id: UUID, *, lock: bool = False,
) -> Conversation:
    user_id, department_id = await conversation_scope(session, token, base_id)
    row = await ConversationRepository(session).get_owned(conversation_id, user_id, base_id, department_id=department_id, lock=lock)
    if row is None:
        raise ConversationNotFound
    return row


async def create(
    session: AsyncSession, token: str, base_id: UUID | None, payload: ConversationCreate,
) -> ConversationResponse:
    async with session.begin():
        user_id, department_id = await conversation_scope(session, token, base_id)
        row = await ConversationRepository(session).create({
            "title": payload.title, "knowledge_base_id": base_id, "user_id": user_id, "department_id": department_id,
        })
        return ConversationResponse.model_validate(row)


async def list_conversations(
    session: AsyncSession, token: str, base_id: UUID | None, page: PageParams,
) -> Page[ConversationResponse]:
    user_id, department_id = await conversation_scope(session, token, base_id)
    rows, total = await ConversationRepository(session).list_owned(user_id, base_id, page, department_id=department_id)
    return Page[ConversationResponse](
        items=[ConversationResponse.model_validate(row) for row in rows],
        page=page.page, page_size=page.page_size, total=total,
    )


async def history(
    session: AsyncSession, token: str, base_id: UUID | None, conversation_id: UUID, page: PageParams,
) -> Page[TurnResponse]:
    conversation = await owned(session, token, base_id, conversation_id)
    rows = await ConversationRepository(session).turns(conversation_id, page)
    return Page[TurnResponse](
        items=[TurnResponse.model_validate(row) for row in rows],
        page=page.page, page_size=page.page_size, total=conversation.revision,
    )


async def send(
    session: AsyncSession, index: VectorIndex | None, chat: ChatProvider | None, token: str,
    base_id: UUID | None, conversation_id: UUID, payload: AnswerRequest,
) -> TurnResponse:
    async with session.begin():
        conversation = await owned(session, token, base_id, conversation_id)
        revision = conversation.revision
        department_id = conversation.department_id
        questions = await ConversationRepository(session).recent_questions(
            conversation_id, RECENT_QUESTION_COUNT + OLDER_QUESTION_COUNT
        )
    context, summary = build_context(questions)
    scope = {"department_id": department_id} if base_id is None else {}
    response = await answer_question(
        session, index, chat, token, base_id, payload, history=context, summary=summary, **scope
    )
    async with session.begin():
        conversation = await owned(session, token, base_id, conversation_id, lock=True)
        if conversation.revision != revision:
            raise ConversationChanged
        conversation.revision += 1
        turn = await BaseRepository(session, ConversationTurn).create({
            "conversation_id": conversation_id, "ordinal": conversation.revision,
            "question": payload.question, "response": response.model_dump(mode="json"),
        })
        return TurnResponse.model_validate(turn)
