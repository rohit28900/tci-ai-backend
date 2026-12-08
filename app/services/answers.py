from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Document
from ..schemas.answer import AnswerRequest, AnswerResponse, Citation
from ..schemas.search import SearchRequest
from ..storage.chat import AnswerModelUnavailable, ChatProvider
from ..storage.vectors import VectorIndex
from .knowledge_bases import KnowledgeBaseNotFound
from .search import department_base_ids, require_visible_base, search_knowledge_base


def insufficient() -> AnswerResponse:
    return AnswerResponse(
        status="insufficient_evidence",
        answer="I couldn't find enough evidence in this knowledge base to answer.",
    )


async def answer_question(
    session: AsyncSession, index: VectorIndex | None, chat: ChatProvider | None, token: str,
    knowledge_base_id: UUID | None, payload: AnswerRequest, *, history: list[str] | None = None,
    summary: str = "", department_id: UUID | None = None,
) -> AnswerResponse:
    search_scope = {}
    if knowledge_base_id is None:
        if department_id is None:
            raise KnowledgeBaseNotFound
        search_scope = {"department_id": department_id}

    if chat is None:
        async with session.begin():
            if department_id is not None:
                await department_base_ids(session, token, department_id)
            else:
                await require_visible_base(session, token, knowledge_base_id)
        raise AnswerModelUnavailable
    query = payload.question
    retrieval_context = " ".join(filter(None, (summary, *(history or []))))
    if retrieval_context and len(query) < 998:
        remaining = 1000 - len(query) - 2
        query += "\n\n" + retrieval_context[-remaining:]
    matches = await search_knowledge_base(
        session, index, token, knowledge_base_id, SearchRequest(query=query, limit=payload.source_limit), **search_scope
    )
    hits = []
    seen = set()
    for hit in matches.hits:
        key = (hit.filename, hit.page_number, hit.excerpt)
        if key not in seen:
            seen.add(key)
            hits.append(hit)
    if not hits:
        return insufficient()
    excerpts = [hit.excerpt for hit in hits]
    if history or summary:
        generated = await chat.answer(payload.question, excerpts, history=history, summary=summary)
    else:
        generated = await chat.answer(payload.question, excerpts)
    async with session.begin():
        if department_id is not None:
            base_ids = await department_base_ids(session, token, department_id)
        else:
            await require_visible_base(session, token, knowledge_base_id)
            base_ids = [knowledge_base_id]
        source_ids = {hit.document_id for hit in hits}
        active_count = await session.scalar(select(func.count(Document.id)).where(
            Document.id.in_(source_ids),
            Document.knowledge_base_id.in_(base_ids),
            Document.storage_status == "stored",
            Document.superseded_at.is_(None),
        ))
        if active_count != len(source_ids):
            return insufficient()
    if not generated.answer or not generated.sources or any(source > len(hits) for source in generated.sources):
        return insufficient()
    citations = []
    for number in dict.fromkeys(generated.sources):
        hit = hits[number - 1]
        citations.append(Citation(
            source=number, document_id=hit.document_id, filename=hit.filename,
            chunk_ordinal=hit.chunk_ordinal, page_number=hit.page_number, excerpt=hit.excerpt,
        ))
    return AnswerResponse(status="answered", answer=generated.answer, citations=citations)
