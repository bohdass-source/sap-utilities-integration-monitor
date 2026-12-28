"""Entries that were read but do not fit the contract.

Skipping such an entry keeps one bad record from blocking a source. It may have been the awaited reply,
though, so it limits the observation horizon until it becomes readable or somebody acknowledges it.
"""

import hashlib
import json
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, cast, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.persistence.models import InboxEvent, RejectedEntry, Source
from app.services.freshness import NEVER


@dataclass(frozen=True)
class Rejected:
    reference: str
    error: str
    reported_at: datetime | None = None


def reference_of(position: int, payload: dict[str, Any]) -> str:
    """Identifies an entry without keeping anything of its content."""
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    return f"{position}:{digest[:12]}"


async def record(session: AsyncSession, source: Source, entries: Sequence[Rejected]) -> None:
    """An entry without a usable time can stand for anything after the last complete reading."""
    if not entries:
        return
    oldest = source.last_success_at or await _oldest_event(session, source) or NEVER
    await session.execute(
        insert(RejectedEntry)
        .values(
            [
                {
                    "id": uuid.uuid4(),
                    "workspace_id": source.workspace_id,
                    "source_id": source.id,
                    "reference": entry.reference,
                    "error": entry.error,
                    "occurred_at": entry.reported_at or oldest,
                }
                for entry in entries
            ]
        )
        .on_conflict_do_nothing()
    )


async def _oldest_event(session: AsyncSession, source: Source) -> datetime | None:
    """Until the first reading is complete, the entry may belong to any event read so far."""
    time = cast(InboxEvent.payload["occurred_at"].astext, DateTime(timezone=True))
    return await session.scalar(select(func.min(time)).where(InboxEvent.source_id == source.id))


async def open_references(session: AsyncSession, source_id: uuid.UUID) -> set[str]:
    return set(
        await session.scalars(
            select(RejectedEntry.reference).where(
                RejectedEntry.source_id == source_id, RejectedEntry.acknowledged_at.is_(None)
            )
        )
    )


async def settle(
    session: AsyncSession, source_id: uuid.UUID, references: Collection[str], user_id: uuid.UUID | None = None
) -> int:
    """Lift the limit, because the entry can be read now or a person checked it."""
    if not references:
        return 0
    settled = await session.scalars(
        update(RejectedEntry)
        .where(
            RejectedEntry.source_id == source_id,
            RejectedEntry.reference.in_(references),
            RejectedEntry.acknowledged_at.is_(None),
        )
        .values(acknowledged_at=func.now(), acknowledged_by=user_id)
        .returning(RejectedEntry.id)
    )
    return len(settled.all())
