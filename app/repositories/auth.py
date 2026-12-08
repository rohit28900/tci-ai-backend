from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.pagination import PageParams
from ..models.identity import User, UserSession
from .base import BaseRepository


class UserRepository(BaseRepository[User]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, User)

    async def find_by_email(self, email: str) -> User | None:
        return await self.session.scalar(select(User).where(User.email == email))

    async def create_pending(self, email: str, password_hash: str) -> UUID | None:
        return await self.session.scalar(
            insert(User).values(
                email=email, password_hash=password_hash, signup_pending=True, is_active=False, is_admin=False,
            )
            .on_conflict_do_nothing(index_elements=[User.email]).returning(User.id)
        )

    async def list_by_signup_status(self, params: PageParams, pending: bool) -> tuple[list[User], int]:
        query = select(User).where(User.signup_pending.is_(pending))
        total = await self.session.scalar(select(func.count()).select_from(query.subquery()))
        users = await self.session.scalars(query.order_by(User.id).offset(params.offset).limit(params.page_size))
        return list(users), total or 0

    async def approve_signup(self, user_id: UUID) -> User | None:
        return await self.session.scalar(
            update(User).where(User.id == user_id, User.signup_pending.is_(True))
            .values(signup_pending=False, is_active=True).returning(User)
        )

    async def find_session_user(self, digest: str) -> User | None:
        return await self.session.scalar(
            select(User)
            .join(UserSession, User.id == UserSession.user_id)
            .where(
                UserSession.token_digest == digest,
                UserSession.expires_at > func.now(),
                User.is_active.is_(True),
            )
        )

    async def revoke_session(self, digest: str) -> bool:
        result = await self.session.execute(
            delete(UserSession).where(UserSession.token_digest == digest).returning(UserSession.token_digest)
        )
        return result.scalar_one_or_none() is not None
