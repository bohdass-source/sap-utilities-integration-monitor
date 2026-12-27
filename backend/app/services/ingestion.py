"""Event intake: identity check, quarantine, and one transaction for event plus processing job."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import metrics
from app.core.clock import workspace_now
from app.domain.events import EventIn, canonical_payload, payload_hash, redact_text
from app.persistence.models import InboxEvent, Quarantine, Source, Workspace
from app.services import jobs


class IngestResult(StrEnum):
    ACCEPTED = "ACCEPTED"
    DUPLICATE = "DUPLICATE"
    REPLAYED = "REPLAYED"
    CONFLICT = "CONFLICT"


@dataclass(frozen=True)
class Delivery:
    event: EventIn
    # True when the collector re-reads its own overlap window. That is no redelivery by the source.
    replayed: bool = False


async def ingest(
    session: AsyncSession, workspace: Workspace, source: Source, deliveries: Sequence[Delivery]
) -> list[IngestResult]:
    now = workspace_now(workspace)
    hashes = [payload_hash(d.event) for d in deliveries]
    first: dict[str, int] = {}
    for index, delivery in enumerate(deliveries):
        first.setdefault(delivery.event.event_id, index)
    if not first:
        return []

    rows = []
    for index in first.values():
        event = deliveries[index].event
        payload = canonical_payload(event)
        payload["error"] = redact_text(event.error)
        rows.append(
            {
                "id": uuid.uuid4(),
                "workspace_id": workspace.id,
                "source_id": source.id,
                "event_id": event.event_id,
                "payload_hash": hashes[index],
                "payload": payload,
                # Replayed demo history keeps its business time; recorded_at holds the real one.
                "received_at": event.occurred_at if workspace.clock_mode == "demo" else now,
            }
        )
    inserted = {
        event_id: inbox_id
        for inbox_id, event_id in await session.execute(
            insert(InboxEvent)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["workspace_id", "source_id", "event_id"])
            .returning(InboxEvent.id, InboxEvent.event_id)
        )
    }
    stored = {
        event_id: (inbox_id, digest)
        for inbox_id, event_id, digest in await session.execute(
            select(InboxEvent.id, InboxEvent.event_id, InboxEvent.payload_hash).where(
                InboxEvent.workspace_id == workspace.id,
                InboxEvent.source_id == source.id,
                InboxEvent.event_id.in_(first),
            )
        )
    }

    results: list[IngestResult] = []
    new_jobs = [{"inbox_id": str(inbox_id)} for inbox_id in inserted.values()]
    for index, delivery in enumerate(deliveries):
        event_id = delivery.event.event_id
        inbox_id, digest = stored[event_id]
        if event_id in inserted and first[event_id] == index:
            result = IngestResult.ACCEPTED
        elif digest == hashes[index]:
            result = IngestResult.REPLAYED if delivery.replayed else IngestResult.DUPLICATE
            if result is IngestResult.DUPLICATE:
                await session.execute(
                    update(InboxEvent)
                    .where(InboxEvent.id == inbox_id)
                    .values(redelivery_count=InboxEvent.redelivery_count + 1, last_redelivery_at=now)
                )
        else:
            result = IngestResult.CONFLICT
            if await _quarantine(session, workspace, inbox_id, delivery.event, hashes[index]):
                new_jobs.append({"conflict_inbox_id": str(inbox_id)})
        results.append(result)
        metrics.INGESTED.labels(result.value).inc()
    await jobs.enqueue_many(session, workspace.id, jobs.PROCESS_EVENT, new_jobs)
    return results


async def _quarantine(
    session: AsyncSession, workspace: Workspace, inbox_id: uuid.UUID, event: EventIn, digest: str
) -> bool:
    payload = canonical_payload(event)
    payload["error"] = redact_text(event.error)
    created = await session.scalar(
        insert(Quarantine)
        .values(
            id=uuid.uuid4(),
            workspace_id=workspace.id,
            inbox_id=inbox_id,
            event_id=event.event_id,
            payload_hash=digest,
            payload=payload,
            received_at=event.occurred_at if workspace.clock_mode == "demo" else workspace_now(workspace),
        )
        .on_conflict_do_nothing()
        .returning(Quarantine.id)
    )
    return created is not None
