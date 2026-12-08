from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from ..database.session import get_session
from ..schemas.auth import LoginRequest, LoginResponse, SignupRequest, UserResponse
from ..schemas.errors import ErrorResponse
from ..services import auth

router = APIRouter(prefix="/api/v1/auth", tags=["auth"], responses={401: {"model": ErrorResponse}})
bearer = HTTPBearer(auto_error=False)
Session = Annotated[AsyncSession, Depends(get_session)]


def require_token(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> str:
    if credentials is None or len(credentials.credentials) != 43:
        raise auth.AuthenticationFailed
    return credentials.credentials


Token = Annotated[str, Depends(require_token)]


@router.post("/signup", status_code=202)
async def signup(payload: SignupRequest, request: Request, session: Session) -> Response:
    await auth.request_signup(session, payload, request.state.request_id)
    return Response(status_code=202, headers={"Cache-Control": "no-store"})


@router.post("/login")
async def login(payload: LoginRequest, request: Request, response: Response, session: Session) -> LoginResponse:
    response.headers["Cache-Control"] = "no-store"
    return await auth.sign_in(session, payload, request.state.request_id)


@router.get("/me")
async def me(session: Session, token: Token, response: Response) -> UserResponse:
    response.headers["Cache-Control"] = "no-store"
    return UserResponse.model_validate(await auth.current_user(session, token))


@router.post("/logout", status_code=204)
async def logout(request: Request, session: Session, token: Token) -> Response:
    await auth.sign_out(session, token, request.state.request_id)
    return Response(status_code=204)
