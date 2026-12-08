from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    limit: int = Field(default=5, ge=1, le=20)


class SearchHit(BaseModel):
    document_id: UUID
    filename: str
    chunk_ordinal: int
    page_number: int | None = None
    excerpt: str
    score: float


class SearchResponse(BaseModel):
    hits: list[SearchHit]
