from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import KnowledgeBase, User
from ..repositories.knowledge_bases import KnowledgeBaseRepository
from ..repositories.search import find_ready_chunks
from ..schemas.search import SearchHit, SearchRequest, SearchResponse
from ..storage.vectors import VectorIndex, VectorIndexUnavailable
from .auth import current_user
from .knowledge_bases import KnowledgeBaseNotFound


async def require_visible_base(session: AsyncSession, token: str, knowledge_base_id: UUID) -> User:
    user = await current_user(session, token)
    if await KnowledgeBaseRepository(session).get_visible(user, knowledge_base_id) is None:
        raise KnowledgeBaseNotFound
    return user


async def department_base_ids(session: AsyncSession, token: str, department_id: UUID) -> list[UUID]:
    user = await current_user(session, token)
    if user.department_id != department_id:
        raise KnowledgeBaseNotFound
    return list(await session.scalars(select(KnowledgeBase.id).where(
        KnowledgeBase.is_active.is_(True), KnowledgeBase.department_id == department_id,
    )))


async def search_knowledge_base(
    session: AsyncSession, index: VectorIndex | None, token: str,
    knowledge_base_id: UUID | None, payload: SearchRequest, *, department_id: UUID | None = None,
) -> SearchResponse:
    async def authorized_base_ids() -> list[UUID]:
        if knowledge_base_id is not None:
            await require_visible_base(session, token, knowledge_base_id)
            return [knowledge_base_id]
        if department_id is None:
            raise KnowledgeBaseNotFound
        return await department_base_ids(session, token, department_id)

    async with session.begin():
        base_ids = await authorized_base_ids()
    if not base_ids:
        return SearchResponse(hits=[])
    if index is None:
        raise VectorIndexUnavailable
    matches = await index.search(knowledge_base_id if knowledge_base_id is not None else base_ids,
                                 payload.query, min(payload.limit * 3, 60))
    async with session.begin():
        current_ids = await authorized_base_ids()
        chunks = await find_ready_chunks(session, current_ids, matches)
    hits = []
    for match in matches:
        chunk = chunks.pop((match.document_id, match.ordinal), None)
        if chunk is None:
            continue
        filename, content, page_number = chunk
        hits.append(SearchHit(
            document_id=match.document_id, filename=filename, chunk_ordinal=match.ordinal,
            excerpt=content, page_number=page_number, score=match.score,
        ))
        if len(hits) == payload.limit:
            break
    return SearchResponse(hits=hits)
