import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.persistence.models import Notification, OutboxMessage
from app.services import audit


async def dispatch(session: AsyncSession, limit: int = 200) -> int:
    """Deliver to the internal notification list. The unique outbox reference makes a repeat harmless."""
    messages = list(
        await session.scalars(
            select(OutboxMessage)
            .where(OutboxMessage.dispatched_at.is_(None))
            .order_by(OutboxMessage.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    for message in messages:
        incident_id = uuid.UUID(message.payload["incident_id"])
        await session.execute(
            insert(Notification)
            .values(
                id=uuid.uuid4(),
                workspace_id=message.workspace_id,
                outbox_id=message.id,
                incident_id=incident_id,
                recipient_team=message.payload["team"],
                kind=message.payload["kind"],
                title=message.payload["title"],
                created_at=message.created_at,
            )
            .on_conflict_do_nothing()
        )
        message.dispatched_at = message.created_at
        audit.publish(session, message.workspace_id, "notification", incident_id)
    return len(messages)
