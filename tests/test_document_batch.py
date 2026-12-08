from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient

from app.controllers import documents as controller
from app.core.config import Settings
from app.database.session import get_session
from app.main import create_app
from app.schemas.document import DocumentResponse


def test_batch_preserves_successes_and_rejects_invalid_batches(monkeypatch):
    app = create_app(Settings(app_env="test", database_url="postgresql+psycopg://tci:test@localhost/tci"))
    session = MagicMock()
    session.begin.return_value = MagicMock()
    app.dependency_overrides[get_session] = lambda: session
    monkeypatch.setattr(controller.documents, "ensure_upload_access", AsyncMock())
    monkeypatch.setattr(controller, "MAX_BATCH_BYTES", 32)
    base_id = uuid4()

    async def store(session, store, token, base_id, filename, content, request_id, *, scanner=None):
        controller.documents.describe_file(filename, content)
        if filename == "duplicate.txt":
            raise controller.documents.DuplicateDocument
        return DocumentResponse(
            id=uuid4(), knowledge_base_id=base_id, filename=filename, media_type="text/plain",
            size_bytes=len(content), sha256="0" * 64, storage_status="stored", created_at=datetime.now(UTC),
        )

    upload = AsyncMock(side_effect=store)
    monkeypatch.setattr(controller.documents, "upload_document", upload)
    path = f"/api/v1/admin/knowledge-bases/{base_id}/documents/batch"
    headers = {"Authorization": "Bearer " + "x" * 43}

    with TestClient(app) as client:
        app.state.object_store = MagicMock()
        result = client.post(
            path, headers=headers, files=[
                ("files", ("duplicate.txt", b"ok")),
                ("files", ("good.txt", b"ok")),
                ("files", ("bad.exe", b"bad")),
            ],
        )
        assert result.status_code == 200
        assert [item["status"] for item in result.json()["results"]] == ["rejected", "stored", "rejected"]
        assert result.json()["results"][0]["code"] == "duplicate_document"
        assert result.json()["results"][2]["code"] == "invalid_document"

        result = client.post(path, headers=headers, files=[("files", ("large.txt", b"x" * 33))])
        assert result.status_code == 413
        assert result.json()["error"]["code"] == "document_batch_too_large"

        result = client.post(path, headers=headers, files=[("files", ("file.txt", b"x"))] * 6)
        assert result.status_code == 422
        assert result.json()["error"]["code"] == "invalid_document_batch"
        assert upload.await_count == 3
