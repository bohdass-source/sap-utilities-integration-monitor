"""How far the monitor has reliably seen a source. Deadlines may only be judged inside this horizon."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import DateTime, cast, func, select
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import CollectionState
from app.persistence.models import InboxEvent, Job, Observation, Source

NEVER = datetime(1970, 1, 1, tzinfo=UTC)


def observed_until(source: Source) -> datetime:
    if source.last_success_at is None:
        return NEVER
    if source.adapter == "push":
        return source.last_success_at + timedelta(seconds=source.stale_after_seconds)
    return source.last_success_at


async def horizons(session: AsyncSession, workspace_id: uuid.UUID) -> dict[uuid.UUID, datetime]:
    """Observation horizon per source.

    Reading a source is not enough: the reply may already sit unprocessed in the inbox. The horizon
    therefore ends at the oldest accepted event that has no observation yet.
    """
    backlog = {
        source_id: oldest
        for source_id, oldest in await session.execute(
            select(
                InboxEvent.source_id,
                func.min(cast(InboxEvent.payload["occurred_at"].astext, DateTime(timezone=True))),
            )
            .join(Job, cast(Job.payload["inbox_id"].astext, UUID(as_uuid=True)) == InboxEvent.id)
            .outerjoin(Observation, Observation.inbox_id == InboxEvent.id)
            .where(
                Job.workspace_id == workspace_id,
                Job.kind == "process_event",
                Job.status.in_(("PENDING", "LEASED")),
                Observation.id.is_(None),
            )
            .group_by(InboxEvent.source_id)
        )
    }
    result = {}
    for source in await session.scalars(select(Source).where(Source.workspace_id == workspace_id)):
        seen = observed_until(source)
        result[source.id] = min(seen, backlog.get(source.id, seen))
    return result


def freshness(source: Source, now: datetime) -> str:
    if source.collection_state != CollectionState.ACTIVE:
        return source.collection_state
    if source.last_success_at is None:
        return "NO_DATA"
    age = now - source.last_success_at
    return "STALE" if age > timedelta(seconds=source.stale_after_seconds) else "FRESH"
