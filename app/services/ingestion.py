from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ..repositories.audit import append_audit_event
from ..repositories.documents import DocumentRepository
from ..repositories.ingestion import IngestionRepository
from ..repositories.knowledge_bases import KnowledgeBaseRepository
from ..schemas.audit import AuditEventCreate
from ..schemas.ingestion import IngestionJobResponse
from .auth import current_user
from .departments import require_admin
from .documents import DocumentNotFound
from .knowledge_bases import KnowledgeBaseNotFound


RETRYABLE_INGESTION_ERRORS = frozenset({"vector_index_unavailable", "object_storage_unavailable", "lease_expired"})


class IngestionJobNotFound(Exception):
    pass


async def require_stored_document(session: AsyncSession, knowledge_base_id: UUID, document_id: UUID) -> None:
    document = await DocumentRepository(session).get_by_id(document_id)
    if document is None or document.knowledge_base_id != knowledge_base_id or document.storage_status != "stored":
        raise DocumentNotFound


async def queue_document(
    session: AsyncSession, token: str, knowledge_base_id: UUID, document_id: UUID, request_id: str, *, retry_failed: bool = False,
) -> tuple[IngestionJobResponse, bool]:
    async with session.begin():
        actor_id = await require_admin(session, token)
        # Serialize enqueue with knowledge base archival and concurrent submissions.
        base = await KnowledgeBaseRepository(session).get_for_update(knowledge_base_id)
        if base is None or not base.is_active:
            raise KnowledgeBaseNotFound
        await require_stored_document(session, knowledge_base_id, document_id)
        repository = IngestionRepository(session)
        existing = await repository.find_for_document(document_id)
        if existing is not None:
            if not (retry_failed and existing.status == "failed" and existing.error_code in RETRYABLE_INGESTION_ERRORS):
                return IngestionJobResponse.model_validate(existing), False
            existing.status = "queued"
            existing.attempt_count = 0
            existing.lease_until = None
            existing.error_code = None
            existing.requested_by = actor_id
            existing.request_id = request_id
            await append_audit_event(session, AuditEventCreate(
                actor_id=str(actor_id), action="document.ingestion.retry", resource_id=str(document_id),
                outcome="success", request_id=request_id,
            ))
            return IngestionJobResponse.model_validate(existing), True
        job = await repository.create({
            "document_id": document_id, "requested_by": actor_id, "request_id": request_id,
        })
        await append_audit_event(session, AuditEventCreate(
            actor_id=str(actor_id), action="document.ingestion.queue", resource_id=str(document_id),
            outcome="success", request_id=request_id,
        ))
        return IngestionJobResponse.model_validate(job), True


async def get_status(
    session: AsyncSession, token: str, knowledge_base_id: UUID, document_id: UUID,
) -> IngestionJobResponse:
    user = await current_user(session, token)
    if await KnowledgeBaseRepository(session).get_visible(user, knowledge_base_id) is None:
        raise KnowledgeBaseNotFound
    await require_stored_document(session, knowledge_base_id, document_id)
    job = await IngestionRepository(session).find_for_document(document_id)
    if job is None:
        raise IngestionJobNotFound
    return IngestionJobResponse.model_validate(job)
