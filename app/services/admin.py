from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.pagination import Page, PageParams
from ..core.telemetry import MODEL_TOKENS
from ..models import Department, Document, IngestionJob, KnowledgeBase, User
from ..repositories.audit import append_audit_event
from ..repositories.auth import UserRepository
from ..schemas.audit import AuditEventCreate
from ..schemas.auth import UserResponse
from ..schemas.document import AdminDocumentFilters, AdminDocumentRow
from .auth import SignupPending
from .departments import UserNotFound, require_admin
from .ingestion import RETRYABLE_INGESTION_ERRORS


class OwnRoleChange(Exception):
    pass


class Overview(BaseModel):
    documents: int
    users: int
    departments: int
    knowledge_bases: int
    ready_documents: int
    processing_documents: int
    failed_documents: int


class ModelTokenUsage(BaseModel):
    operation: str
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None


async def model_usage(session: AsyncSession, token: str) -> list[ModelTokenUsage]:
    await require_admin(session, token)
    counts = {
        (sample.labels["operation"], sample.labels["direction"]): int(sample.value)
        for metric in MODEL_TOKENS.collect()
        for sample in metric.samples
        if sample.name == "tci_model_tokens_total"
    }
    return [
        ModelTokenUsage(
            operation=operation,
            input_tokens=counts.get((operation, "input")),
            output_tokens=counts.get((operation, "output")),
            total_tokens=counts.get((operation, "total")),
        )
        for operation in ("chat", "embedding")
    ]


IN_PROGRESS = ("queued", "processing", "extracted", "indexing")


async def overview(session: AsyncSession, token: str) -> Overview:
    await require_admin(session, token)
    status_counts = (await session.execute(
        select(
            func.count(Document.id),
            func.count().filter(IngestionJob.status == "ready"),
            func.count().filter(IngestionJob.status.in_(IN_PROGRESS)),
            func.count().filter(IngestionJob.status == "failed"),
            select(func.count()).select_from(User).where(User.signup_pending.is_(False)).scalar_subquery(),
            select(func.count()).select_from(Department).scalar_subquery(),
            select(func.count()).select_from(KnowledgeBase).where(KnowledgeBase.is_active.is_(True)).scalar_subquery(),
        ).select_from(Document)
        .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
        .outerjoin(IngestionJob, IngestionJob.document_id == Document.id)
        .where(Document.storage_status == "stored", Document.superseded_at.is_(None), KnowledgeBase.is_active.is_(True))
    )).one()
    documents, ready, processing, failed, users, departments, knowledge_bases = status_counts
    return Overview(documents=documents, ready_documents=ready, processing_documents=processing,
                    failed_documents=failed, users=users, departments=departments, knowledge_bases=knowledge_bases)


async def list_documents(session: AsyncSession, token: str, filters: AdminDocumentFilters) -> Page[AdminDocumentRow]:
    await require_admin(session, token)
    status = func.coalesce(IngestionJob.status, "uploaded")
    query = (
        select(
            Document.id, Document.filename, Document.size_bytes, Document.created_at, Document.version,
            KnowledgeBase.id.label("knowledge_base_id"), KnowledgeBase.name.label("knowledge_base_name"),
            Department.name.label("department_name"), status.label("status"), IngestionJob.error_code,
        )
        .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
        .outerjoin(Department, Department.id == KnowledgeBase.department_id)
        .outerjoin(IngestionJob, IngestionJob.document_id == Document.id)
        .where(Document.storage_status == "stored", Document.superseded_at.is_(None), KnowledgeBase.is_active.is_(True))
    )
    if name := filters.query.strip():
        query = query.where(Document.filename.icontains(name, autoescape=True))
    if filters.department_id is not None:
        query = query.where(KnowledgeBase.department_id == filters.department_id)
    if filters.status == "in_progress":
        query = query.where(IngestionJob.status.in_(IN_PROGRESS))
    elif filters.status is not None:
        query = query.where(status == filters.status)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await session.execute(
        query.order_by(Document.created_at.desc(), Document.id).offset(filters.offset).limit(filters.page_size)
    )).mappings()
    return Page[AdminDocumentRow](
        items=[AdminDocumentRow(**row, can_retry=row.status == "failed" and row.error_code in RETRYABLE_INGESTION_ERRORS)
               for row in rows],
        total=total or 0, page=filters.page, page_size=filters.page_size,
    )


async def list_users(session: AsyncSession, token: str, params: PageParams, *, pending: bool = False) -> Page[UserResponse]:
    await require_admin(session, token)
    rows, total = await UserRepository(session).list_by_signup_status(params, pending)
    return Page[UserResponse](
        items=[UserResponse.model_validate(user) for user in rows],
        total=total, page=params.page, page_size=params.page_size,
    )


async def approve_signup(session: AsyncSession, token: str, user_id: UUID, request_id: str) -> UserResponse:
    async with session.begin():
        await session.execute(select(func.pg_advisory_xact_lock(43119, 1)))
        actor = await require_admin(session, token)
        repository = UserRepository(session)
        user = await repository.approve_signup(user_id)
        if user is not None:
            await append_audit_event(session, AuditEventCreate(
                actor_id=str(actor), action="auth.signup.approve", resource_id=str(user_id),
                outcome="success", request_id=request_id,
            ))
        else:
            user = await repository.get_by_id(user_id)
            if user is None:
                raise UserNotFound
        return UserResponse.model_validate(user)


async def update_role(session: AsyncSession, token: str, user_id: UUID, is_admin: bool, request_id: str) -> UserResponse:
    async with session.begin():
        # Serialize administrator grants and revocations before checking the caller.
        await session.execute(select(func.pg_advisory_xact_lock(43119, 1)))
        actor = await require_admin(session, token)
        if actor == user_id:
            raise OwnRoleChange
        repository = UserRepository(session)
        user = await repository.get_by_id(user_id)
        if user is None:
            raise UserNotFound
        if user.signup_pending:
            raise SignupPending
        if user.is_admin != is_admin:
            await repository.update(user, {"is_admin": is_admin})
            await append_audit_event(session, AuditEventCreate(
                actor_id=str(actor), action="user.admin.grant" if is_admin else "user.admin.revoke",
                resource_id=str(user_id), outcome="success", request_id=request_id,
            ))
        return UserResponse.model_validate(user)
