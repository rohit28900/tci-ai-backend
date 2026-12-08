from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException

from ..core.pagination import Page, PageParams
from ..schemas.document import BatchUploadResponse, DocumentDownload, DocumentResponse, UploadResult
from ..services import documents
from ..services.auth import AuthenticationFailed
from ..services.departments import AdminRequired
from ..services.knowledge_bases import KnowledgeBaseNotFound
from ..storage.malware import MalwareDetected, MalwareScannerUnavailable
from ..storage.objects import ObjectStorageUnavailable
from .auth import Session, Token

router = APIRouter(prefix="/api/v1", tags=["documents"])
multipart_schema = {
    "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["file"],
        "properties": {"file": {"type": "string", "format": "binary"}},
    }}}}
}


MAX_BATCH_FILES = 5
MAX_BATCH_BYTES = 25 * 1024 * 1024
batch_multipart_schema = {
    "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["files"],
        "properties": {"files": {
            "type": "array", "minItems": 1, "maxItems": MAX_BATCH_FILES,
            "items": {"type": "string", "format": "binary"},
        }},
    }}}}
}


@asynccontextmanager
async def open_uploads(
    request: Request, field: str, count: int, byte_budget: int,
) -> AsyncIterator[list[UploadFile]]:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "multipart/form-data":
        raise documents.InvalidDocument
    limit = byte_budget + 65536
    total = 0

    async def bounded_receive():
        nonlocal total
        message = await request.receive()
        total += len(message.get("body", b""))
        if total > limit:
            raise MultiPartException("Upload exceeds the request limit.")
        return message

    bounded = Request(request.scope, receive=bounded_receive)
    try:
        form = await bounded.form(max_files=count, max_fields=0)
    except (HTTPException, MultiPartException):
        if total > limit:
            if count > 1:
                raise documents.BatchTooLarge from None
            raise documents.DocumentTooLarge from None
        if count > 1:
            raise documents.InvalidDocumentBatch from None
        raise documents.InvalidDocument from None
    try:
        files = [
            value for key, value in form.multi_items() if key == field and isinstance(value, UploadFile)
        ]
        if not files or len(files) != len(form.multi_items()):
            if count > 1:
                raise documents.InvalidDocumentBatch
            raise documents.InvalidDocument
        if count > 1 and sum(file.size or 0 for file in files) > byte_budget:
            raise documents.BatchTooLarge
        yield files
    finally:
        await form.close()


@router.post("/admin/knowledge-bases/{knowledge_base_id}/documents", status_code=201, openapi_extra=multipart_schema)
async def upload(knowledge_base_id: UUID, request: Request, session: Session, token: Token) -> DocumentResponse:
    return await receive_document(knowledge_base_id, request, session, token)


async def receive_document(
    knowledge_base_id: UUID, request: Request, session: Session, token: Token,
    *, replaces_document_id: UUID | None = None,
) -> DocumentResponse:
    async with session.begin():
        await documents.ensure_upload_access(session, token, knowledge_base_id)
    store = request.app.state.object_store
    if store is None:
        raise ObjectStorageUnavailable
    scanner = request.app.state.upload_scanner
    if scanner is None and request.app.state.upload_scan_required:
        raise MalwareScannerUnavailable
    async with open_uploads(request, "file", 1, documents.MAX_FILE_BYTES) as (file,):
        return await documents.upload_document(
            session, store, token, knowledge_base_id, file.filename or "",
            await file.read(documents.MAX_FILE_BYTES + 1), request.state.request_id, scanner=scanner, replaces_document_id=replaces_document_id,
        )


@router.post(
    "/admin/knowledge-bases/{knowledge_base_id}/documents/{document_id}/revisions",
    status_code=201, openapi_extra=multipart_schema,
)
async def upload_revision(
    knowledge_base_id: UUID, document_id: UUID, request: Request, session: Session, token: Token,
) -> DocumentResponse:
    return await receive_document(knowledge_base_id, request, session, token, replaces_document_id=document_id)


@router.post(
    "/admin/knowledge-bases/{knowledge_base_id}/documents/batch", openapi_extra=batch_multipart_schema,
)
async def upload_batch(knowledge_base_id: UUID, request: Request, session: Session, token: Token) -> BatchUploadResponse:
    async with session.begin():
        await documents.ensure_upload_access(session, token, knowledge_base_id)
    store = request.app.state.object_store
    if store is None:
        raise ObjectStorageUnavailable
    scanner = request.app.state.upload_scanner
    if scanner is None and request.app.state.upload_scan_required:
        raise MalwareScannerUnavailable

    results = []
    async with open_uploads(request, "files", MAX_BATCH_FILES, MAX_BATCH_BYTES) as files:
        for file in files:
            filename = file.filename or ""
            try:
                stored = await documents.upload_document(
                    session, store, token, knowledge_base_id, filename,
                    await file.read(documents.MAX_FILE_BYTES + 1), request.state.request_id, scanner=scanner,
                )
            except documents.DuplicateDocument:
                result = UploadResult(filename=filename, status="rejected", code="duplicate_document")
            except documents.DocumentUploadInProgress:
                result = UploadResult(filename=filename, status="rejected", code="document_upload_in_progress")
            except documents.InvalidDocument:
                result = UploadResult(filename=filename, status="rejected", code="invalid_document")
            except documents.DocumentTooLarge:
                result = UploadResult(filename=filename, status="rejected", code="document_too_large")
            except MalwareDetected:
                result = UploadResult(filename=filename, status="rejected", code="document_malware_detected")
            except MalwareScannerUnavailable:
                result = UploadResult(filename=filename, status="failed", code="malware_scanner_unavailable")
            except ObjectStorageUnavailable:
                result = UploadResult(filename=filename, status="failed", code="object_storage_unavailable")
            except (AuthenticationFailed, AdminRequired, KnowledgeBaseNotFound):
                result = UploadResult(filename=filename, status="failed", code="upload_access_lost")
            else:
                result = UploadResult(filename=stored.filename, status="stored", document=stored)
            results.append(result)
    return BatchUploadResponse(results=results)


@router.get("/knowledge-bases/{knowledge_base_id}/documents")
async def browse(
    knowledge_base_id: UUID, session: Session, token: Token, params: Annotated[PageParams, Query()]
) -> Page[DocumentResponse]:
    return await documents.list_documents(session, token, knowledge_base_id, params)


@router.post("/knowledge-bases/{knowledge_base_id}/documents/{document_id}/download-url")
async def download_url(
    knowledge_base_id: UUID, document_id: UUID, request: Request, response: Response, session: Session, token: Token,
) -> DocumentDownload:
    response.headers["Cache-Control"] = "no-store"
    return await documents.create_download_url(
        session, request.app.state.object_store, token, knowledge_base_id, document_id, request.state.request_id,
    )
