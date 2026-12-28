"""Periodic process. It only enqueues work; the worker stays the single executor.

Run as ``python -m app.workers.scheduler``. Several instances are harmless because pending jobs are
deduplicated in the database.
"""

import asyncio
import logging
import signal
from datetime import timedelta

from prometheus_client import start_http_server
from sqlalchemy import delete, func, select

from app.adapters.registry import readable_adapters
from app.core.clock import workspace_now
from app.core.config import get_settings
from app.core.logging import log, setup_logging
from app.domain.enums import CollectionState
from app.persistence.db import dispose_engine, transaction
from app.persistence.models import FetchAttempt, IdempotencyKey, Job, Session, Source, StreamEvent, Workspace
from app.services import jobs
from app.services.processing import due_process_ids
from app.workers.health import beat

logger = logging.getLogger(__name__)


async def tick() -> None:
    settings = get_settings()
    async with transaction() as session:
        for workspace in await session.scalars(select(Workspace)):
            if await due_process_ids(session, workspace, limit=1):
                await jobs.enqueue(session, workspace.id, jobs.EVALUATE, {}, dedupe_key="evaluate")
            if workspace.clock_mode != "system":
                continue  # demo time stands still, so there is nothing new to read
            stale_before = workspace_now(workspace) - timedelta(seconds=settings.live_poll_seconds)
            for source in await session.scalars(
                select(Source).where(
                    Source.workspace_id == workspace.id,
                    Source.adapter.not_in(("push", "jsonl")),
                    Source.collection_state != CollectionState.PAUSED,
                    func.coalesce(Source.last_attempt_at, stale_before) <= stale_before,
                )
            ):
                if source.adapter not in readable_adapters():
                    source.collection_state = CollectionState.NOT_CONFIGURED
                    continue
                source.collection_state = CollectionState.ACTIVE
                await jobs.enqueue_collect(session, source)


async def cleanup() -> None:
    """Retention for technical rows only. Business history and audit are never removed here."""
    async with transaction() as session:
        week = func.now() - timedelta(days=7)
        await session.execute(delete(Job).where(Job.status == "DONE", Job.finished_at < week))
        await session.execute(
            delete(StreamEvent).where(StreamEvent.created_at < func.now() - timedelta(days=1))
        )
        await session.execute(delete(IdempotencyKey).where(IdempotencyKey.created_at < week))
        await session.execute(delete(FetchAttempt).where(FetchAttempt.recorded_at < week))
        await session.execute(delete(Session).where(Session.expires_at < week))


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    start_http_server(settings.metrics_port)
    stop = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(name, stop.set)
    log(logger, "scheduler.started")
    ticks = 0
    while not stop.is_set():
        try:
            await tick()
            if ticks % 720 == 0:
                await cleanup()
            beat("scheduler")
        except Exception:
            logger.exception("scheduler.tick_failed")
        ticks += 1
        try:
            await asyncio.wait_for(stop.wait(), settings.scheduler_interval_seconds)
        except TimeoutError:
            continue
    await dispose_engine()
    log(logger, "scheduler.stopped")


if __name__ == "__main__":
    asyncio.run(main())
