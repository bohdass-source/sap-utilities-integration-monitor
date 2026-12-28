"""How far the monitor has reliably seen a source. Deadlines may only be judged inside this horizon."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import DateTime, cast, func, select
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import CollectionState
from app.persistence.models import InboxEvent, Job, Observation, RejectedEntry, Source

NEVER = datetime(1970, 1, 1, tzinfo=UTC)
# A push source cannot tell "nothing happened" from "the sender is down". Its silence counts as observed only
# for this long, which is well below the shortest useful deadline. Heartbeats extend it.
PUSH_ALLOWANCE = timedelta(minutes=5)
INSTANT = timedelta(microseconds=1)


def observed_until(source: Source) -> datetime:
    if source.last_success_at is None:
        return NEVER
    if source.adapter == "push":
        return source.last_success_at + PUSH_ALLOWANCE
    return source.last_success_at


async def horizons(session: AsyncSession, workspace_id: uuid.UUID) -> dict[uuid.UUID, datetime]:
    """Observation horizon per source.

    Reading a source is not enough. The reply may sit unprocessed in the inbox, its processing may have
    failed for good, or it may be an entry that nobody could read. The horizon therefore ends right before
    the oldest of them.
    """
    limits = {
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
                Job.status != "DONE",
                Observation.id.is_(None),
            )
            .group_by(InboxEvent.source_id)
        )
    }
    for source_id, oldest in await session.execute(
        select(RejectedEntry.source_id, func.min(RejectedEntry.occurred_at))
        .where(RejectedEntry.workspace_id == workspace_id, RejectedEntry.acknowledged_at.is_(None))
        .group_by(RejectedEntry.source_id)
    ):
        limits[source_id] = min(oldest, limits.get(source_id, oldest))
    result = {}
    for source in await session.scalars(select(Source).where(Source.workspace_id == workspace_id)):
        seen = observed_until(source)
        limit = limits.get(source.id)
        result[source.id] = min(seen, limit - INSTANT) if limit else seen
    return result


def freshness(source: Source, now: datetime) -> str:
    if source.collection_state != CollectionState.ACTIVE:
        return source.collection_state
    if source.last_success_at is None:
        return "NO_DATA"
    age = now - source.last_success_at
    return "STALE" if age > timedelta(seconds=source.stale_after_seconds) else "FRESH"
