from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from ..core.pagination import Page, PageParams
from ..schemas.errors import ErrorResponse
from ..schemas.knowledge_base import KnowledgeBaseResponse, KnowledgeBaseWrite
from ..services import knowledge_bases
from .auth import Session, Token

router = APIRouter(prefix="/api/v1", tags=["knowledge bases"], responses={401: {"model": ErrorResponse}})
admin_responses = {403: {"model": ErrorResponse}}
write_responses = {**admin_responses, 404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}}


@router.get("/knowledge-bases")
async def browse(
    session: Session, token: Token, params: Annotated[PageParams, Query()]
) -> Page[KnowledgeBaseResponse]:
    return await knowledge_bases.list_knowledge_bases(session, token, params)


@router.get("/knowledge-bases/{knowledge_base_id}", responses={404: {"model": ErrorResponse}})
async def get(knowledge_base_id: UUID, session: Session, token: Token) -> KnowledgeBaseResponse:
    return await knowledge_bases.get_knowledge_base(session, token, knowledge_base_id)


@router.get("/admin/knowledge-bases", responses=admin_responses)
async def admin_list(
    session: Session, token: Token, params: Annotated[PageParams, Query()]
) -> Page[KnowledgeBaseResponse]:
    return await knowledge_bases.list_knowledge_bases(session, token, params, administration=True)


@router.post("/admin/knowledge-bases", status_code=201, responses=write_responses)
async def create(
    payload: KnowledgeBaseWrite, request: Request, session: Session, token: Token
) -> KnowledgeBaseResponse:
    return await knowledge_bases.save_knowledge_base(session, token, payload, request.state.request_id)


@router.put("/admin/knowledge-bases/{knowledge_base_id}", responses=write_responses)
async def update(
    knowledge_base_id: UUID, payload: KnowledgeBaseWrite, request: Request, session: Session, token: Token
) -> KnowledgeBaseResponse:
    return await knowledge_bases.save_knowledge_base(
        session, token, payload, request.state.request_id, knowledge_base_id
    )


@router.post(
    "/admin/knowledge-bases/{knowledge_base_id}/archive",
    status_code=204, responses={**admin_responses, 404: {"model": ErrorResponse}},
)
async def archive(knowledge_base_id: UUID, request: Request, session: Session, token: Token) -> Response:
    await knowledge_bases.archive_knowledge_base(session, token, knowledge_base_id, request.state.request_id)
    return Response(status_code=204)
