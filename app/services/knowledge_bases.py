from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.pagination import Page, PageParams
from ..models import Department
from ..repositories.audit import append_audit_event
from ..repositories.base import BaseRepository
from ..repositories.knowledge_bases import KnowledgeBaseRepository
from ..schemas.audit import AuditEventCreate
from ..schemas.knowledge_base import KnowledgeBaseResponse, KnowledgeBaseWrite
from .auth import current_user
from .departments import DepartmentNotFound, require_admin


class KnowledgeBaseNotFound(Exception):
    pass


class KnowledgeBaseSlugConflict(Exception):
    pass


async def list_knowledge_bases(
    session: AsyncSession, token: str, params: PageParams, *, administration: bool = False
) -> Page[KnowledgeBaseResponse]:
    repository = KnowledgeBaseRepository(session)
    if administration:
        await require_admin(session, token)
        rows, total = await repository.list(params)
    else:
        user = await current_user(session, token)
        rows, total = await repository.list_visible(user, params)
    return Page[KnowledgeBaseResponse](
        items=[KnowledgeBaseResponse.model_validate(row) for row in rows],
        page=params.page, page_size=params.page_size, total=total,
    )


async def get_knowledge_base(session: AsyncSession, token: str, knowledge_base_id: UUID) -> KnowledgeBaseResponse:
    user = await current_user(session, token)
    row = await KnowledgeBaseRepository(session).get_visible(user, knowledge_base_id)
    if row is None:
        raise KnowledgeBaseNotFound
    return KnowledgeBaseResponse.model_validate(row)


async def save_knowledge_base(
    session: AsyncSession, token: str, payload: KnowledgeBaseWrite, request_id: str,
    knowledge_base_id: UUID | None = None,
) -> KnowledgeBaseResponse:
    try:
        async with session.begin():
            actor_id = await require_admin(session, token)
            repo = KnowledgeBaseRepository(session)
            if knowledge_base_id is not None:
                row = await repo.get_for_update(knowledge_base_id)
                if row is None or not row.is_active:
                    raise KnowledgeBaseNotFound
            if payload.department_id is not None:
                if await BaseRepository(session, Department).get_by_id(payload.department_id) is None:
                    raise DepartmentNotFound
            if knowledge_base_id is None:
                row = await repo.create(payload.model_dump())
                action = "knowledge_base.create"
            else:
                await repo.update(row, payload.model_dump())
                action = "knowledge_base.update"
            await append_audit_event(session, AuditEventCreate(
                actor_id=str(actor_id), action=action, resource_id=str(row.id),
                outcome="success", request_id=request_id,
            ))
            return KnowledgeBaseResponse.model_validate(row)
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "uq_knowledge_bases_slug":
            raise KnowledgeBaseSlugConflict from exc
        raise


async def archive_knowledge_base(
    session: AsyncSession, token: str, knowledge_base_id: UUID, request_id: str
) -> None:
    async with session.begin():
        actor_id = await require_admin(session, token)
        repo = KnowledgeBaseRepository(session)
        row = await repo.get_for_update(knowledge_base_id)
        if row is None:
            raise KnowledgeBaseNotFound
        if row.is_active:
            await repo.update(row, {"is_active": False})
            await append_audit_event(session, AuditEventCreate(
                actor_id=str(actor_id), action="knowledge_base.archive", resource_id=str(row.id),
                outcome="success", request_id=request_id,
            ))
