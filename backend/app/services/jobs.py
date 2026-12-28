"""PostgreSQL job queue with leases.

A lease is committed before any work starts, so no transaction stays open during a network call. A job is
finished only by its current lease owner, inside the same transaction as the business effect. If a worker
dies, the lease expires and another worker repeats the job; the effect itself is idempotent.
"""

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.config import get_settings
from app.persistence.models import Job, Source

PROCESS_EVENT = "process_event"
COLLECT = "collect_source"
EVALUATE = "evaluate_deadlines"


class LeaseLost(Exception):
    """Another worker took over; the caller must roll back."""


async def enqueue(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    kind: str,
    payload: dict[str, Any],
    *,
    dedupe_key: str | None = None,
    delay: timedelta = timedelta(0),
) -> None:
    await enqueue_many(session, workspace_id, kind, [payload], dedupe_key=dedupe_key, delay=delay)


async def enqueue_many(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    kind: str,
    payloads: list[dict[str, Any]],
    *,
    dedupe_key: str | None = None,
    delay: timedelta = timedelta(0),
) -> None:
    if not payloads:
        return
    statement = insert(Job).values(
        [
            {
                "id": uuid.uuid4(),
                "workspace_id": workspace_id,
                "kind": kind,
                "payload": payload,
                "status": "PENDING",
                "attempts": 0,
                "run_at": func.now() + delay,
                "dedupe_key": dedupe_key,
            }
            for payload in payloads
        ]
    )
    await session.execute(statement.on_conflict_do_nothing())


async def enqueue_collect(session: AsyncSession, source: Source) -> None:
    await enqueue(
        session,
        source.workspace_id,
        COLLECT,
        {"source_id": str(source.id)},
        dedupe_key=f"collect:{source.id}",
    )


async def claim(session: AsyncSession, kind: str, owner: str, limit: int) -> list[Job]:
    """Lease due jobs of one workspace. The caller commits before doing the work."""
    due = or_(
        and_(Job.status == "PENDING", Job.run_at <= func.now()),
        and_(Job.status == "LEASED", Job.lease_until < func.now()),
    )
    settings = get_settings()
    # Jobs whose worker died on every attempt must not circulate forever.
    await session.execute(
        update(Job)
        .where(
            Job.kind == kind,
            Job.status == "LEASED",
            Job.lease_until < func.now(),
            Job.attempts >= settings.job_max_attempts,
        )
        .values(status="DEAD", last_error="LEASE_EXPIRED", finished_at=func.now(), lease_owner=None)
    )
    workspace_id = await session.scalar(
        select(Job.workspace_id).where(Job.kind == kind, due).order_by(Job.run_at, Job.seq).limit(1)
    )
    if workspace_id is None:
        return []
    jobs = list(
        await session.scalars(
            select(Job)
            .where(Job.kind == kind, Job.workspace_id == workspace_id, due)
            .order_by(Job.run_at, Job.seq)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    if jobs:
        await session.execute(
            update(Job)
            .where(Job.id.in_([job.id for job in jobs]))
            .values(
                status="LEASED",
                lease_owner=owner,
                lease_until=func.now() + timedelta(seconds=settings.job_lease_seconds),
                attempts=Job.attempts + 1,
            )
            .execution_options(synchronize_session=False)
        )
    return jobs


async def extend(session: AsyncSession, job_id: uuid.UUID, owner: str) -> None:
    lease = timedelta(seconds=get_settings().job_lease_seconds)
    kept = await session.scalar(
        update(Job)
        .where(Job.id == job_id, Job.status == "LEASED", Job.lease_owner == owner)
        .values(lease_until=func.now() + lease)
        .returning(Job.id)
    )
    if kept is None:
        raise LeaseLost


async def complete(session: AsyncSession, job_ids: list[uuid.UUID], owner: str) -> None:
    done = await session.scalars(
        update(Job)
        .where(Job.id.in_(job_ids), Job.status == "LEASED", Job.lease_owner == owner)
        .values(status="DONE", lease_owner=None, lease_until=None, finished_at=func.now(), last_error=None)
        .returning(Job.id)
    )
    if len(done.all()) != len(job_ids):
        raise LeaseLost


async def fail(session: AsyncSession, job_id: uuid.UUID, owner: str, error: str) -> None:
    job = await session.scalar(
        select(Job)
        .where(Job.id == job_id, Job.status == "LEASED", Job.lease_owner == owner)
        .with_for_update()
    )
    if job is None:
        return
    replaced = job.dedupe_key is not None and await session.scalar(
        select(Job.id)
        .where(
            Job.workspace_id == job.workspace_id, Job.dedupe_key == job.dedupe_key, Job.status == "PENDING"
        )
        .limit(1)
    )
    job.last_error = error
    job.lease_owner = job.lease_until = None
    if replaced:
        # A newer job with the same task already waits, and only one of them may be pending.
        job.status = "DONE"
        job.finished_at = await session.scalar(select(func.now()))
    elif job.attempts >= get_settings().job_max_attempts:
        job.status = "DEAD"
        job.finished_at = await session.scalar(select(func.now()))
    else:
        job.status = "PENDING"
        backoff = timedelta(seconds=min(60, 2**job.attempts))
        job.run_at = await session.scalar(select(func.now() + backoff))  # type: ignore[assignment]


async def requeue_dead(session: AsyncSession) -> int:
    """Give dead jobs another chance. Of several with the same task only the newest is needed."""
    newest = (
        select(func.max(Job.seq))
        .where(Job.dedupe_key.is_not(None), Job.status.in_(("DEAD", "PENDING")))
        .group_by(Job.workspace_id, Job.dedupe_key)
    )
    waiting = aliased(Job)
    has_successor = exists().where(
        waiting.workspace_id == Job.workspace_id,
        waiting.dedupe_key == Job.dedupe_key,
        waiting.status == "PENDING",
    )
    await session.execute(
        update(Job)
        .where(
            Job.status == "DEAD",
            Job.dedupe_key.is_not(None),
            or_(has_successor, Job.seq.not_in(newest)),
        )
        .values(status="DONE", finished_at=func.now())
        .execution_options(synchronize_session=False)
    )
    requeued = await session.scalars(
        update(Job)
        .where(Job.status == "DEAD")
        .values(status="PENDING", attempts=0, run_at=func.now(), finished_at=None)
        .returning(Job.id)
    )
    return len(requeued.all())


async def pending_count(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.workspace_id == workspace_id, Job.status.in_(("PENDING", "LEASED")))
        )
        or 0
    )
