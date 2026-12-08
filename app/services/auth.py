import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from ..core.passwords import dummy_hash, hash_password, verify_password
from ..models.identity import User, UserSession
from ..repositories.audit import append_audit_event
from ..repositories.auth import UserRepository
from ..schemas.audit import AuditEventCreate
from ..schemas.auth import LoginRequest, LoginResponse, SignupRequest

SESSION_TTL_SECONDS = 8 * 60 * 60


class AuthenticationFailed(Exception):
    pass


class SignupPending(Exception):
    pass


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def request_signup(session: AsyncSession, payload: SignupRequest, request_id: str) -> None:
    email = payload.email.lower()
    encoded = await hash_password(payload.password.get_secret_value())
    async with session.begin():
        user_id = await UserRepository(session).create_pending(email, encoded)
        if user_id is not None:
            await append_audit_event(session, AuditEventCreate(
                action="auth.signup.request", resource_id=str(user_id), outcome="success", request_id=request_id,
            ))


async def sign_in(session: AsyncSession, payload: LoginRequest, request_id: str) -> LoginResponse:
    repository = UserRepository(session)
    user = await repository.find_by_email(payload.email.lower())
    # Release the read transaction before expensive password verification.
    user_id = user.id if user else None
    encoded = user.password_hash if user else dummy_hash
    await session.rollback()
    valid = await verify_password(payload.password.get_secret_value(), encoded)
    async with session.begin():
        current = await repository.get_by_id(user_id) if user_id and valid else None
        pending = bool(current and current.signup_pending and current.password_hash == encoded)
        if current and current.is_active and current.password_hash == encoded:
            token = secrets.token_urlsafe(32)
            session.add(UserSession(
                token_digest=_digest(token),
                user_id=current.id,
                expires_at=datetime.now(UTC) + timedelta(seconds=SESSION_TTL_SECONDS),
            ))
            await append_audit_event(session, AuditEventCreate(
                actor_id=str(current.id), action="auth.login", outcome="success", request_id=request_id
            ))
            return LoginResponse(access_token=token, expires_in=SESSION_TTL_SECONDS)
        await append_audit_event(session, AuditEventCreate(
            action="auth.login", outcome="denied", request_id=request_id
        ))
    if pending:
        raise SignupPending
    raise AuthenticationFailed


async def current_user(session: AsyncSession, token: str) -> User:
    user = await UserRepository(session).find_session_user(_digest(token))
    if user is None:
        raise AuthenticationFailed
    return user


async def sign_out(session: AsyncSession, token: str, request_id: str) -> None:
    digest = _digest(token)
    repository = UserRepository(session)
    async with session.begin():
        user = await repository.find_session_user(digest)
        deleted = await repository.revoke_session(digest)
        if user and deleted:
            await append_audit_event(session, AuditEventCreate(
                actor_id=str(user.id), action="auth.logout", outcome="success", request_id=request_id
            ))
