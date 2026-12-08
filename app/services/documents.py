import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from ..core.pagination import Page, PageParams
from ..models import Document
from ..repositories.audit import append_audit_event
from ..repositories.documents import DocumentRepository
from ..repositories.ingestion import IngestionRepository
from ..repositories.knowledge_bases import KnowledgeBaseRepository
from ..schemas.audit import AuditEventCreate
from ..schemas.document import DocumentDownload, DocumentResponse
from ..storage.malware import ClamAVScanner, MalwareDetected
from ..storage.objects import ObjectStore, ObjectStorageUnavailable
from .auth import current_user
from .departments import require_admin
from .knowledge_bases import KnowledgeBaseNotFound

MAX_FILE_BYTES = 10 * 1024 * 1024
DOWNLOAD_TTL_SECONDS = 60
UPLOAD_RESERVATION_TIMEOUT = timedelta(minutes=15)


class DocumentRevisionConflict(Exception):
    pass


class DuplicateDocument(Exception):
    pass


class DocumentUploadInProgress(Exception):
    pass


class InvalidDocument(Exception):
    pass


class DocumentTooLarge(Exception):
    pass


class BatchTooLarge(Exception):
    pass


class InvalidDocumentBatch(Exception):
    pass


class DocumentNotFound(Exception):
    pass


def describe_file(name: str, content: bytes) -> tuple[str, str]:
    filename = PurePosixPath(name.replace("\\", "/")).name.strip()
    if not filename or len(filename) > 255 or any(not char.isprintable() for char in filename) or not content:
        raise InvalidDocument
    if len(content) > MAX_FILE_BYTES:
        raise DocumentTooLarge
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix == ".pdf" and content.startswith(b"%PDF-"):
        return filename, "application/pdf"
    if suffix in {".txt", ".md"} and b"\0" not in content:
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            raise InvalidDocument from None
        return filename, "text/markdown" if suffix == ".md" else "text/plain"
    raise InvalidDocument


async def ensure_upload_access(
    session: AsyncSession, token: str, knowledge_base_id: UUID, *, lock: bool = False,
) -> tuple[UUID, UUID | None]:
    actor_id = await require_admin(session, token)
    repo = KnowledgeBaseRepository(session)
    base = await (repo.get_for_update(knowledge_base_id) if lock else repo.get_by_id(knowledge_base_id))
    if base is None or not base.is_active:
        raise KnowledgeBaseNotFound
    return actor_id, base.department_id


async def upload_document(
    session: AsyncSession, store: ObjectStore, token: str, knowledge_base_id: UUID,
    filename: str, content: bytes, request_id: str, *, scanner: ClamAVScanner | None = None,
    replaces_document_id: UUID | None = None,
) -> DocumentResponse:
    filename, media_type = describe_file(filename, content)
    sha256 = hashlib.sha256(content).hexdigest()
    if scanner is not None:
        async with session.begin():
            actor_id, _ = await ensure_upload_access(session, token, knowledge_base_id)
        try:
            await scanner.scan(content)
        except MalwareDetected:
            async with session.begin():
                await append_audit_event(session, AuditEventCreate(
                    actor_id=str(actor_id), action="document.upload.malware_blocked",
                    resource_id=str(knowledge_base_id), outcome="denied", request_id=request_id,
                ))
            raise
    document_id = uuid4()
    repo = DocumentRepository(session)
    async with session.begin():
        actor_id, department_id = await ensure_upload_access(session, token, knowledge_base_id, lock=True)
        existing = await repo.active_copy_status(
            knowledge_base_id, sha256, datetime.now(UTC) - UPLOAD_RESERVATION_TIMEOUT,
        )
        if existing == "stored":
            raise DuplicateDocument
        if existing == "pending":
            raise DocumentUploadInProgress
        previous = None
        if replaces_document_id is not None:
            previous = await repo.get_by_id(replaces_document_id)
            if previous is None or previous.knowledge_base_id != knowledge_base_id or previous.storage_status != "stored":
                raise DocumentNotFound
            if previous.superseded_at is not None:
                raise DocumentRevisionConflict
        prefix = f"departments/{department_id}" if department_id is not None else "shared"
        key = f"{prefix}/knowledge-bases/{knowledge_base_id}/documents/{document_id}"
        await repo.create({
            "id": document_id, "knowledge_base_id": knowledge_base_id, "uploaded_by": actor_id,
            "replaces_document_id": replaces_document_id, "version": previous.version + 1 if previous else 1,
            "filename": filename, "media_type": media_type, "size_bytes": len(content),
            "sha256": sha256, "object_key": key, "storage_status": "pending",
        })

    try:
        await store.put(key, content, media_type)
    except ObjectStorageUnavailable:
        async with session.begin():
            await repo.update(await repo.get_by_id(document_id), {"storage_status": "failed"})
        raise

    async with session.begin():
        await ensure_upload_access(session, token, knowledge_base_id, lock=True)
        document = await session.get(Document, document_id, populate_existing=True)
        if document is None or document.storage_status != "pending":
            raise ObjectStorageUnavailable
        previous = (
            await session.get(Document, replaces_document_id, populate_existing=True)
            if replaces_document_id is not None else None
        )
        if previous is not None and previous.superseded_at is not None:
            await repo.update(document, {"storage_status": "failed"})
        else:
            await repo.update(document, {"storage_status": "stored"})
            if previous is not None:
                await repo.update(previous, {"superseded_at": datetime.now(UTC)})
                await IngestionRepository(session).create({
                    "document_id": document.id, "requested_by": actor_id, "request_id": request_id,
                })
            await append_audit_event(session, AuditEventCreate(
                actor_id=str(actor_id), action="document.revision.publish" if previous else "document.upload",
                resource_id=str(document_id), outcome="success", request_id=request_id,
            ))
            return DocumentResponse.model_validate(document)
    raise DocumentRevisionConflict


async def list_documents(
    session: AsyncSession, token: str, knowledge_base_id: UUID, params: PageParams
) -> Page[DocumentResponse]:
    user = await current_user(session, token)
    if await KnowledgeBaseRepository(session).get_visible(user, knowledge_base_id) is None:
        raise KnowledgeBaseNotFound
    rows, total = await DocumentRepository(session).list_stored(knowledge_base_id, params)
    return Page[DocumentResponse](
        items=[DocumentResponse.model_validate(row) for row in rows],
        page=params.page, page_size=params.page_size, total=total,
    )


async def create_download_url(
    session: AsyncSession, store: ObjectStore | None, token: str, knowledge_base_id: UUID,
    document_id: UUID, request_id: str,
) -> DocumentDownload:
    async with session.begin():
        user = await current_user(session, token)
        if await KnowledgeBaseRepository(session).get_visible(user, knowledge_base_id) is None:
            raise KnowledgeBaseNotFound
        document = await DocumentRepository(session).get_by_id(document_id)
        if document is None or document.knowledge_base_id != knowledge_base_id or document.storage_status != "stored":
            raise DocumentNotFound
        if store is None:
            raise ObjectStorageUnavailable
        await append_audit_event(session, AuditEventCreate(
            actor_id=str(user.id), action="document.download_url.issue", resource_id=str(document_id),
            outcome="success", request_id=request_id,
        ))
        url = store.presign_download(document.object_key, document.filename, DOWNLOAD_TTL_SECONDS)
        return DocumentDownload(url=url, expires_in=DOWNLOAD_TTL_SECONDS)
