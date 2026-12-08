from uuid import UUID

from fastapi import APIRouter, Request, Response

from ..schemas.errors import ErrorResponse
from ..schemas.search import SearchRequest, SearchResponse
from ..services.search import search_knowledge_base
from .auth import Session, Token

router = APIRouter(prefix="/api/v1", tags=["search"])


@router.post(
    "/knowledge-bases/{knowledge_base_id}/search",
    responses={code: {"model": ErrorResponse} for code in (401, 404, 503)},
)
async def search(
    knowledge_base_id: UUID, payload: SearchRequest, request: Request,
    response: Response, session: Session, token: Token,
) -> SearchResponse:
    response.headers["Cache-Control"] = "no-store"
    return await search_knowledge_base(session, request.app.state.vector_index, token, knowledge_base_id, payload)
