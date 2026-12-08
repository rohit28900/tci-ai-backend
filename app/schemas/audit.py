from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class AuditEventCreate(BaseModel):
    actor_id: Identifier | None = None
    action: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    resource_id: Identifier | None = None
    outcome: Literal["success", "denied", "failed"]
    request_id: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
