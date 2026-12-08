from uuid import UUID

from fastapi import APIRouter, Request, Response

from ..schemas.ingestion import IngestionJobResponse
from ..services import ingestion
from .auth import Session, Token

router = APIRouter(prefix="/api/v1", tags=["ingestion"])


@router.post(
    "/admin/knowledge-bases/{knowledge_base_id}/documents/{document_id}/ingestion",
    status_code=202,
    responses={200: {"model": IngestionJobResponse, "description": "Existing ingestion job"}},
)
async def queue(
    knowledge_base_id: UUID, document_id: UUID, request: Request,
    response: Response, session: Session, token: Token, retry_failed: bool = False,
) -> IngestionJobResponse:
    job, created = await ingestion.queue_document(
        session, token, knowledge_base_id, document_id, request.state.request_id, retry_failed=retry_failed,
    )
    if not created:
        response.status_code = 200
    return job


@router.get("/knowledge-bases/{knowledge_base_id}/documents/{document_id}/ingestion")
async def status(
    knowledge_base_id: UUID, document_id: UUID, session: Session, token: Token,
) -> IngestionJobResponse:
    return await ingestion.get_status(session, token, knowledge_base_id, document_id)
