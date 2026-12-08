from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ..core.pagination import PageParams


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    knowledge_base_id: UUID
    filename: str
    media_type: str
    size_bytes: int
    sha256: str
    version: int = 1
    storage_status: Literal["stored"]
    created_at: datetime


class UploadResult(BaseModel):
    filename: str
    status: Literal["stored", "rejected", "failed"]
    code: str | None = None
    document: DocumentResponse | None = None


class BatchUploadResponse(BaseModel):
    results: list[UploadResult]


class DocumentDownload(BaseModel):
    url: str
    expires_in: int


class AdminDocumentFilters(PageParams):
    query: str = Field(default="", max_length=255)
    department_id: UUID | None = None
    status: Literal["uploaded", "queued", "processing", "extracted", "indexing", "ready", "failed", "cancelled", "in_progress"] | None = None


class AdminDocumentRow(BaseModel):
    version: int = 1
    id: UUID
    filename: str
    size_bytes: int
    created_at: datetime
    knowledge_base_id: UUID
    knowledge_base_name: str
    department_name: str | None
    status: str
    error_code: str | None
    can_retry: bool = False
