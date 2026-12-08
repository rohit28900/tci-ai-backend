from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict

from ..core.pagination import Page, PageParams
from ..core.telemetry import token_usage_history
from ..schemas.auth import UserResponse
from ..schemas.document import AdminDocumentFilters, AdminDocumentRow
from ..services import admin
from .auth import Session, Token

router = APIRouter(prefix="/api/v1/admin", tags=["administration"])


class RoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_admin: bool


@router.get("/overview", response_model=admin.Overview)
async def overview(session: Session, token: Token):
    return await admin.overview(session, token)


@router.get("/model-usage", response_model=list[admin.ModelTokenUsage])
async def model_usage(session: Session, token: Token, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await admin.model_usage(session, token)


class TokenUsageBucket(BaseModel):
    start_unix_seconds: int
    chat: int | None
    embedding: int | None


@router.get("/model-usage/history", response_model=list[TokenUsageBucket])
async def model_usage_trend(session: Session, token: Token, response: Response):
    await admin.require_admin(session, token)
    response.headers["Cache-Control"] = "no-store"
    return token_usage_history()


@router.get("/documents", response_model=Page[AdminDocumentRow])
async def documents(session: Session, token: Token, filters: Annotated[AdminDocumentFilters, Query()]):
    return await admin.list_documents(session, token, filters)


@router.get("/users", response_model=Page[UserResponse])
async def users(session: Session, token: Token, params: Annotated[PageParams, Query()]):
    return await admin.list_users(session, token, params)


@router.get("/signup-requests", response_model=Page[UserResponse])
async def signup_requests(session: Session, token: Token, params: Annotated[PageParams, Query()], response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await admin.list_users(session, token, params, pending=True)


@router.post("/signup-requests/{user_id}/approve", response_model=UserResponse)
async def approve_signup(user_id: UUID, request: Request, session: Session, token: Token):
    return await admin.approve_signup(session, token, user_id, request.state.request_id)


@router.patch("/users/{user_id}/role", response_model=UserResponse)
async def role(user_id: UUID, payload: RoleUpdate, request: Request, session: Session, token: Token):
    return await admin.update_role(session, token, user_id, payload.is_admin, request.state.request_id)
