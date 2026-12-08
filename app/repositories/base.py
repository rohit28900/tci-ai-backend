from collections.abc import Hashable, Mapping
from typing import Any, Generic, TypeVar

from sqlalchemy import func, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.pagination import PageParams
from ..models.base import Base

Model = TypeVar("Model", bound=Base)


class BaseRepository(Generic[Model]):
    """Shared persistence operations. The service owns transaction boundaries."""

    def __init__(self, session: AsyncSession, model: type[Model]) -> None:
        self.session = session
        self.model = model

    async def get_by_id(self, identifier: Hashable) -> Model | None:
        return await self.session.get(self.model, identifier)

    async def list(self, params: PageParams) -> tuple[list[Model], int]:
        total = await self.session.scalar(select(func.count()).select_from(self.model))
        query = (
            select(self.model)
            .order_by(*inspect(self.model).primary_key)
            .offset(params.offset)
            .limit(params.page_size)
        )
        items = list(await self.session.scalars(query))
        return items, total or 0

    async def create(self, values: Mapping[str, Any]) -> Model:
        instance = self.model(**values)
        self.session.add(instance)
        await self.session.flush()
        return instance

    async def update(self, instance: Model, values: Mapping[str, Any]) -> Model:
        # Callers pass an allowlisted mapping derived from the write schema.
        mapper = inspect(self.model)
        writable = {attribute.key for attribute in mapper.column_attrs}
        primary_keys = {mapper.get_property_by_column(column).key for column in mapper.primary_key}
        if not values.keys() <= writable - primary_keys:
            raise ValueError("Update includes a non-writable field")
        for key, value in values.items():
            setattr(instance, key, value)
        await self.session.flush()
        return instance

    async def delete(self, instance: Model) -> None:
        await self.session.delete(instance)
        await self.session.flush()
