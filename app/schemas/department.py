from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

DepartmentName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
DepartmentSlug = Annotated[str, StringConstraints(
    min_length=1, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
)]


class DepartmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: DepartmentName
    slug: DepartmentSlug


class DepartmentRename(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: DepartmentName


class DepartmentResponse(DepartmentCreate):
    model_config = ConfigDict(from_attributes=True)

    id: UUID


class UserDepartmentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: UUID | None
