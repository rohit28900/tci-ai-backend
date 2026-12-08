from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from ..core.pagination import Page, PageParams
from ..schemas.answer import AnswerRequest
from ..schemas.conversation import ConversationCreate, ConversationResponse, TurnResponse
from ..services import conversations
from .auth import Session, Token

router = APIRouter(prefix="/api/v1/knowledge-bases/{knowledge_base_id}/conversations", tags=["conversations"])
Pagination = Annotated[PageParams, Query()]


@router.post("", status_code=201)
async def create(knowledge_base_id: UUID, payload: ConversationCreate, session: Session, token: Token) -> ConversationResponse:
    return await conversations.create(session, token, knowledge_base_id, payload)


@router.get("")
async def browse(knowledge_base_id: UUID, page: Pagination, session: Session, token: Token) -> Page[ConversationResponse]:
    return await conversations.list_conversations(session, token, knowledge_base_id, page)


@router.get("/{conversation_id}/messages")
async def history(
    knowledge_base_id: UUID, conversation_id: UUID, page: Pagination, response: Response, session: Session, token: Token,
) -> Page[TurnResponse]:
    response.headers["Cache-Control"] = "no-store"
    return await conversations.history(session, token, knowledge_base_id, conversation_id, page)


@router.post("/{conversation_id}/messages", status_code=201)
async def send(
    knowledge_base_id: UUID, conversation_id: UUID, payload: AnswerRequest, request: Request,
    response: Response, session: Session, token: Token,
) -> TurnResponse:
    response.headers["Cache-Control"] = "no-store"
    return await conversations.send(
        session, request.app.state.vector_index, request.app.state.chat_provider, token,
        knowledge_base_id, conversation_id, payload,
    )


department_router = APIRouter(prefix="/api/v1/department/conversations", tags=["department chat"])


@department_router.post("", status_code=201)
async def create_department_chat(payload: ConversationCreate, session: Session, token: Token) -> ConversationResponse:
    return await conversations.create(session, token, None, payload)


@department_router.get("")
async def browse_department_chats(page: Pagination, session: Session, token: Token) -> Page[ConversationResponse]:
    return await conversations.list_conversations(session, token, None, page)


@department_router.get("/{conversation_id}/messages")
async def department_history(
    conversation_id: UUID, page: Pagination, response: Response, session: Session, token: Token,
) -> Page[TurnResponse]:
    response.headers["Cache-Control"] = "no-store"
    return await conversations.history(session, token, None, conversation_id, page)


@department_router.post("/{conversation_id}/messages", status_code=201)
async def department_send(
    conversation_id: UUID, payload: AnswerRequest, request: Request,
    response: Response, session: Session, token: Token,
) -> TurnResponse:
    response.headers["Cache-Control"] = "no-store"
    return await conversations.send(
        session, request.app.state.vector_index, request.app.state.chat_provider, token,
        None, conversation_id, payload,
    )
