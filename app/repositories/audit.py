from sqlalchemy.ext.asyncio import AsyncSession

from ..models import AuditEvent
from ..schemas.audit import AuditEventCreate


async def append_audit_event(session: AsyncSession, event: AuditEventCreate) -> AuditEvent:
    record = AuditEvent(**event.model_dump())
    session.add(record)
    await session.flush()
    return record
