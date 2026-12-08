from alembic import context

import asyncio

from app.core.config import Settings
from app.database.engine import build_engine
from app.models import Base


settings = Settings()

def run_connected_migrations(connection):
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_online_migrations():
    engine = build_engine(settings)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_connected_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    context.configure(
        url=settings.database_url.get_secret_value(),
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(run_online_migrations())
