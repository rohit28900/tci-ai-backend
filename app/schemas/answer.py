from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class AnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    source_limit: int = Field(default=5, ge=1, le=8)


class Citation(BaseModel):
    source: int
    document_id: UUID
    filename: str
    chunk_ordinal: int
    page_number: int | None = None
    excerpt: str


class AnswerResponse(BaseModel):
    status: Literal["answered", "insufficient_evidence"]
    answer: str
    citations: list[Citation] = Field(default_factory=list)
