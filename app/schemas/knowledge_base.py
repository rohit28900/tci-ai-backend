from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints


class KnowledgeBaseWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    slug: Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")]
    description: Annotated[str, StringConstraints(max_length=2000)] = ""
    department_id: UUID | None


class KnowledgeBaseResponse(KnowledgeBaseWrite):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    is_active: bool
