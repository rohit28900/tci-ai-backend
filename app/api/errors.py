from enum import StrEnum

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import Scope

from ..schemas.errors import ErrorDetail, ErrorResponse
from ..services.admin import OwnRoleChange
from ..services.auth import AuthenticationFailed, SignupPending
from ..services.conversations import ConversationChanged, ConversationNotFound
from ..services.departments import AdminRequired, DepartmentNotFound, DepartmentSlugConflict, UserNotFound
from ..services.documents import (
    BatchTooLarge, DocumentNotFound, DocumentRevisionConflict, DocumentTooLarge, DocumentUploadInProgress,
    DuplicateDocument, InvalidDocument, InvalidDocumentBatch,
)
from ..storage.chat import AnswerModelUnavailable
from ..storage.malware import MalwareDetected, MalwareScannerUnavailable
from ..storage.objects import ObjectStorageUnavailable
from ..storage.vectors import VectorIndexUnavailable
from ..services.ingestion import IngestionJobNotFound
from ..services.knowledge_bases import KnowledgeBaseNotFound, KnowledgeBaseSlugConflict
from ..services.readiness import DatabaseUnavailable


class ErrorCode(StrEnum):
    INVALID_REQUEST = "invalid_request"
    SERVICE_UNAVAILABLE = "service_unavailable"
    INTERNAL_ERROR = "internal_error"


def error_response(
    scope: Scope, status: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorDetail(code=code, message=message, request_id=scope["state"]["request_id"])
    )
    return JSONResponse(body.model_dump(), status_code=status, headers=headers)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AuthenticationFailed)
    async def authentication_error(request: Request, exc: AuthenticationFailed) -> JSONResponse:
        return error_response(
            request.scope, 401, "authentication_failed", "Invalid credentials or session.",
            {"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
        )

    @app.exception_handler(OwnRoleChange)
    async def own_role_change(request: Request, exc: OwnRoleChange) -> JSONResponse:
        return error_response(request.scope, 409, "own_role_change", "You cannot change your own administrator role.")

    @app.exception_handler(SignupPending)
    async def signup_pending(request: Request, exc: SignupPending) -> JSONResponse:
        return error_response(
            request.scope, 403, "signup_pending", "This account is awaiting administrator approval.",
            {"Cache-Control": "no-store"},
        )

    @app.exception_handler(AdminRequired)
    async def forbidden(request: Request, exc: AdminRequired) -> JSONResponse:
        return error_response(request.scope, 403, "admin_required", "Administrator access is required.")

    @app.exception_handler(DepartmentNotFound)
    async def missing_department(request: Request, exc: DepartmentNotFound) -> JSONResponse:
        return error_response(request.scope, 404, "department_not_found", "Department not found.")

    @app.exception_handler(UserNotFound)
    async def missing_user(request: Request, exc: UserNotFound) -> JSONResponse:
        return error_response(request.scope, 404, "user_not_found", "User not found.")

    @app.exception_handler(DepartmentSlugConflict)
    async def conflicting_department(request: Request, exc: DepartmentSlugConflict) -> JSONResponse:
        return error_response(request.scope, 409, "department_slug_conflict", "Department slug already exists.")

    @app.exception_handler(KnowledgeBaseNotFound)
    async def missing_knowledge_base(request: Request, exc: KnowledgeBaseNotFound) -> JSONResponse:
        return error_response(request.scope, 404, "knowledge_base_not_found", "Knowledge base not found.")

    @app.exception_handler(KnowledgeBaseSlugConflict)
    async def conflicting_knowledge_base(request: Request, exc: KnowledgeBaseSlugConflict) -> JSONResponse:
        return error_response(request.scope, 409, "knowledge_base_slug_conflict", "Knowledge base slug already exists.")

    @app.exception_handler(BatchTooLarge)
    async def oversized_batch(request: Request, exc: BatchTooLarge) -> JSONResponse:
        return error_response(request.scope, 413, "document_batch_too_large", "The batch limit is 25 MiB.")

    @app.exception_handler(InvalidDocumentBatch)
    async def invalid_batch(request: Request, exc: InvalidDocumentBatch) -> JSONResponse:
        return error_response(request.scope, 422, "invalid_document_batch", "Provide 1 to 5 files in the files field.")

    @app.exception_handler(IngestionJobNotFound)
    async def missing_ingestion_job(request: Request, exc: IngestionJobNotFound) -> JSONResponse:
        return error_response(request.scope, 404, "ingestion_job_not_found", "Ingestion job not found.")

    @app.exception_handler(MalwareDetected)
    async def blocked_upload(request: Request, exc: MalwareDetected) -> JSONResponse:
        return error_response(request.scope, 422, "document_malware_detected", "The file did not pass malware screening.")

    @app.exception_handler(MalwareScannerUnavailable)
    async def unavailable_scanner(request: Request, exc: MalwareScannerUnavailable) -> JSONResponse:
        return error_response(request.scope, 503, "malware_scanner_unavailable", "Malware scanning is unavailable.")

    @app.exception_handler(DocumentNotFound)
    async def missing_document(request: Request, exc: DocumentNotFound) -> JSONResponse:
        return error_response(request.scope, 404, "document_not_found", "Document not found.")

    @app.exception_handler(DocumentRevisionConflict)
    async def revision_conflict(request: Request, exc: DocumentRevisionConflict) -> JSONResponse:
        return error_response(request.scope, 409, "document_revision_conflict", "A newer revision was published. Refresh and select the current version.")

    @app.exception_handler(DuplicateDocument)
    async def duplicate_document(request: Request, exc: DuplicateDocument) -> JSONResponse:
        return error_response(request.scope, 409, "duplicate_document", "This file already exists in the selected knowledge base.")

    @app.exception_handler(DocumentUploadInProgress)
    async def upload_in_progress(request: Request, exc: DocumentUploadInProgress) -> JSONResponse:
        return error_response(request.scope, 409, "document_upload_in_progress", "An identical file is already being uploaded.")

    @app.exception_handler(InvalidDocument)
    async def invalid_document(request: Request, exc: InvalidDocument) -> JSONResponse:
        return error_response(request.scope, 422, "invalid_document", "Upload a valid PDF, TXT or Markdown file.")

    @app.exception_handler(DocumentTooLarge)
    async def oversized_document(request: Request, exc: DocumentTooLarge) -> JSONResponse:
        return error_response(request.scope, 413, "document_too_large", "The file limit is 10 MiB.")

    @app.exception_handler(ObjectStorageUnavailable)
    async def unavailable_storage(request: Request, exc: ObjectStorageUnavailable) -> JSONResponse:
        return error_response(request.scope, 503, "object_storage_unavailable", "Object storage is unavailable.")

    @app.exception_handler(ConversationNotFound)
    async def missing_conversation(request: Request, exc: ConversationNotFound) -> JSONResponse:
        return error_response(request.scope, 404, "conversation_not_found", "Conversation not found.")

    @app.exception_handler(ConversationChanged)
    async def changed_conversation(request: Request, exc: ConversationChanged) -> JSONResponse:
        return error_response(request.scope, 409, "conversation_changed", "The conversation changed. Send the message again.")

    @app.exception_handler(AnswerModelUnavailable)
    async def unavailable_answer_model(request: Request, exc: AnswerModelUnavailable) -> JSONResponse:
        return error_response(request.scope, 503, "answer_model_unavailable", "The answer model is unavailable.")

    @app.exception_handler(VectorIndexUnavailable)
    async def unavailable_search(request: Request, exc: VectorIndexUnavailable) -> JSONResponse:
        return error_response(request.scope, 503, "vector_search_unavailable", "Semantic search is unavailable.")

    @app.exception_handler(DatabaseUnavailable)
    async def dependency_error(request: Request, exc: DatabaseUnavailable) -> JSONResponse:
        return error_response(
            request.scope, 503, ErrorCode.SERVICE_UNAVAILABLE, "A required service is unavailable."
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return error_response(
            request.scope, 422, ErrorCode.INVALID_REQUEST, "The request did not pass validation."
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return error_response(
            request.scope,
            exc.status_code,
            f"http_{exc.status_code}",
            "The request could not be completed.",
            dict(exc.headers) if exc.headers else None,
        )
