from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from ..core.pagination import Page, PageParams
from ..schemas.auth import UserResponse
from ..schemas.department import DepartmentCreate, DepartmentRename, DepartmentResponse, UserDepartmentUpdate
from ..schemas.errors import ErrorResponse
from ..services import departments
from .auth import Session, Token

router = APIRouter(
    prefix="/api/v1/admin", tags=["departments"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)


@router.get("/departments")
async def list_departments(
    session: Session, token: Token, params: Annotated[PageParams, Query()]
) -> Page[DepartmentResponse]:
    return await departments.list_departments(session, token, params)


@router.post("/departments", status_code=201, responses={409: {"model": ErrorResponse}})
async def create_department(
    request: Request, session: Session, token: Token, payload: DepartmentCreate
) -> DepartmentResponse:
    return await departments.create_department(session, token, payload, request.state.request_id)


@router.patch("/departments/{department_id}", responses={404: {"model": ErrorResponse}})
async def rename_department(
    department_id: UUID, request: Request, session: Session, token: Token, payload: DepartmentRename
) -> DepartmentResponse:
    return await departments.rename_department(session, token, department_id, payload, request.state.request_id)


@router.patch("/users/{user_id}/department", responses={404: {"model": ErrorResponse}})
async def assign_department(
    user_id: UUID, request: Request, session: Session, token: Token, payload: UserDepartmentUpdate
) -> UserResponse:
    return await departments.assign_department(
        session, token, user_id, payload.department_id, request.state.request_id
    )
