from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.database.session import get_session
from app.main import create_app
from app.schemas.search import SearchHit, SearchResponse
from app.services import answers
from app.storage.chat import ModelAnswer


@pytest.mark.parametrize(
    ("sources", "active_count", "expected"),
    [([1, 1], 1, "answered"), ([2], 1, "insufficient_evidence"),
     ([], 1, "insufficient_evidence"), ([1], 0, "insufficient_evidence")],
)
def test_answer_resolves_only_retrieved_citations(monkeypatch, sources, active_count, expected):
    app = create_app(Settings(app_env="test", database_url="postgresql+psycopg://tci:local@localhost/tci"))
    session = MagicMock()
    session.scalar = AsyncMock(return_value=active_count)
    app.dependency_overrides[get_session] = lambda: session
    document_id = uuid4()
    result = SearchResponse(hits=[SearchHit(
        document_id=document_id, filename="policy.md", chunk_ordinal=0, excerpt="Submit by Friday.", score=0.9,
    )])
    result.hits.append(result.hits[0].model_copy(update={"document_id": uuid4(), "score": 0.8}))
    monkeypatch.setattr(answers, "search_knowledge_base", AsyncMock(return_value=result))
    verify_access = AsyncMock()
    monkeypatch.setattr(answers, "require_visible_base", verify_access)
    with TestClient(app) as client:
        app.state.chat_provider = MagicMock(answer=AsyncMock(return_value=ModelAnswer(answer="Friday.", sources=sources)))
        response = client.post(
            f"/api/v1/knowledge-bases/{uuid4()}/answer", json={"question": "When do I submit?"},
            headers={"Authorization": "Bearer " + "x" * 43},
        )
    assert response.status_code == 200
    app.state.chat_provider.answer.assert_awaited_once_with("When do I submit?", ["Submit by Friday."])
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["status"] == expected
    citations = response.json()["citations"]
    if expected == "answered":
        assert [citation["document_id"] for citation in citations] == [str(document_id)]
    else:
        assert citations == []
    verify_access.assert_awaited_once()
