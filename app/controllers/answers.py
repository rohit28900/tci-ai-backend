from uuid import UUID

from fastapi import APIRouter, Request, Response

from ..schemas.answer import AnswerRequest, AnswerResponse
from ..schemas.errors import ErrorResponse
from ..services.answers import answer_question
from .auth import Session, Token

router = APIRouter(prefix="/api/v1", tags=["answers"])


@router.post(
    "/knowledge-bases/{knowledge_base_id}/answer",
    responses={code: {"model": ErrorResponse} for code in (401, 404, 503)},
)
async def answer(
    knowledge_base_id: UUID, payload: AnswerRequest, request: Request,
    response: Response, session: Session, token: Token,
) -> AnswerResponse:
    response.headers["Cache-Control"] = "no-store"
    return await answer_question(
        session, request.app.state.vector_index, request.app.state.chat_provider,
        token, knowledge_base_id, payload,
    )
