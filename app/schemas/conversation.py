from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from .answer import AnswerResponse


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ConversationResponse(ConversationCreate):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    knowledge_base_id: UUID | None
    created_at: datetime


class TurnResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ordinal: int
    question: str
    response: AnswerResponse
    created_at: datetime
