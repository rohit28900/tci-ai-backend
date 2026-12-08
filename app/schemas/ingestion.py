from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class IngestionJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    status: Literal["queued", "processing", "extracted", "indexing", "ready", "failed", "cancelled"]
    created_at: datetime
    error_code: str | None = None
