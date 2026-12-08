from sqlalchemy.ext.asyncio import AsyncEngine

from ..repositories.health import DatabaseProbeFailed, probe_database


class DatabaseUnavailable(Exception):
    """The application cannot serve database-backed requests."""


async def check_database(engine: AsyncEngine) -> None:
    try:
        await probe_database(engine)
    except DatabaseProbeFailed as exc:
        raise DatabaseUnavailable from exc
