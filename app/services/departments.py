from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.pagination import Page, PageParams
from ..models import Department
from ..repositories.audit import append_audit_event
from ..repositories.auth import UserRepository
from ..repositories.base import BaseRepository
from ..schemas.audit import AuditEventCreate
from ..schemas.auth import UserResponse
from ..schemas.department import DepartmentCreate, DepartmentRename, DepartmentResponse
from .auth import current_user


class AdminRequired(Exception):
    pass


class DepartmentNotFound(Exception):
    pass


class DepartmentSlugConflict(Exception):
    pass


class UserNotFound(Exception):
    pass


async def require_admin(session: AsyncSession, token: str) -> UUID:
    user = await current_user(session, token)
    if not user.is_admin:
        raise AdminRequired
    return user.id


async def list_departments(session: AsyncSession, token: str, params: PageParams) -> Page[DepartmentResponse]:
    await require_admin(session, token)
    rows, total = await BaseRepository(session, Department).list(params)
    return Page[DepartmentResponse](
        items=[DepartmentResponse.model_validate(row) for row in rows],
        page=params.page, page_size=params.page_size, total=total,
    )


async def create_department(
    session: AsyncSession, token: str, payload: DepartmentCreate, request_id: str
) -> DepartmentResponse:
    try:
        async with session.begin():
            actor_id = await require_admin(session, token)
            row = await BaseRepository(session, Department).create(payload.model_dump())
            await append_audit_event(session, AuditEventCreate(
                actor_id=str(actor_id), action="department.create", resource_id=str(row.id),
                outcome="success", request_id=request_id,
            ))
            return DepartmentResponse.model_validate(row)
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "uq_departments_slug":
            raise DepartmentSlugConflict from exc
        raise


async def rename_department(
    session: AsyncSession, token: str, department_id: UUID, payload: DepartmentRename, request_id: str
) -> DepartmentResponse:
    async with session.begin():
        actor_id = await require_admin(session, token)
        repository = BaseRepository(session, Department)
        row = await repository.get_by_id(department_id)
        if row is None:
            raise DepartmentNotFound
        await repository.update(row, payload.model_dump())
        await append_audit_event(session, AuditEventCreate(
            actor_id=str(actor_id), action="department.rename", resource_id=str(department_id),
            outcome="success", request_id=request_id,
        ))
        return DepartmentResponse.model_validate(row)


async def assign_department(
    session: AsyncSession, token: str, user_id: UUID, department_id: UUID | None, request_id: str
) -> UserResponse:
    async with session.begin():
        actor_id = await require_admin(session, token)
        repository = UserRepository(session)
        user = await repository.get_by_id(user_id)
        if user is None:
            raise UserNotFound
        if department_id is not None and await BaseRepository(session, Department).get_by_id(department_id) is None:
            raise DepartmentNotFound
        await repository.update(user, {"department_id": department_id})
        await append_audit_event(session, AuditEventCreate(
            actor_id=str(actor_id), action="user.department.update", resource_id=str(user_id),
            outcome="success", request_id=request_id,
        ))
        return UserResponse.model_validate(user)
