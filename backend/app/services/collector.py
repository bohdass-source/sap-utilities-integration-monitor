"""Safe reading of source logs with checkpoints, bounded retries and an overlap window.

The network is never touched inside a transaction. A checkpoint moves only together with its stored page,
so a crash between two pages repeats at most one page, which ingestion recognizes as already known.
"""

import asyncio
import logging
import random
import time
import uuid
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import select

from app.adapters.base import FetchError, Page, SourceAdapter
from app.adapters.registry import build_adapter
from app.core import metrics
from app.core.clock import workspace_now
from app.core.config import get_settings
from app.core.logging import log
from app.domain.enums import CollectionState
from app.domain.events import EventIn
from app.persistence.db import transaction
from app.persistence.models import Checkpoint, FetchAttempt, Source, Workspace
from app.services import incidents, jobs
from app.services.ingestion import Delivery, ingest
from app.services.processing import lock_workspace

logger = logging.getLogger(__name__)


@dataclass
class RunResult:
    items: int = 0
    invalid: int = 0
    error: str | None = None


async def collect(source_id: uuid.UUID, *, job_id: uuid.UUID | None = None, owner: str = "") -> RunResult:
    run_id = uuid.uuid4()
    result = RunResult()
    async with transaction() as session:
        source = await session.get_one(Source, source_id)
        workspace = await session.get_one(Workspace, source.workspace_id)
        checkpoint = await session.scalar(select(Checkpoint).where(Checkpoint.source_id == source_id))
        high_water = checkpoint.high_water if checkpoint else 0
    if source.collection_state != CollectionState.ACTIVE:
        async with transaction() as session:
            if job_id:
                await jobs.complete(session, [job_id], owner)
        return result

    async with build_adapter(workspace, source) as adapter:
        cursor: str | None = None
        try:
            for _ in range(get_settings().collect_max_pages):
                page = await _fetch_with_retry(adapter, cursor, high_water, workspace, source, run_id)
                stored = await _store_page(page, workspace.id, source_id, high_water, job_id, owner)
                result.items += stored.items
                result.invalid += stored.invalid
                if page.next_cursor is None:
                    break
                if page.next_cursor == cursor:
                    raise FetchError("CURSOR_LOOP")
                cursor = page.next_cursor
            else:
                raise FetchError("PAGE_LIMIT")
        except FetchError as error:
            result.error = error.code
            await _finish(workspace.id, source_id, run_id, error, job_id, owner)
            return result
    await _finish(workspace.id, source_id, run_id, None, job_id, owner)
    return result


async def _fetch_with_retry(
    adapter: SourceAdapter,
    cursor: str | None,
    high_water: int,
    workspace: Workspace,
    source: Source,
    run_id: uuid.UUID,
) -> Page:
    """Only reads are repeated, only for transient errors, at most three times and within a time budget."""
    settings = get_settings()
    deadline = time.monotonic() + settings.collect_time_budget_seconds
    attempt = 0
    while True:
        attempt += 1
        try:
            page = await adapter.fetch_page(cursor, high_water)
        except FetchError as error:
            outcome = "RETRYABLE" if error.retryable else "REJECTED"
            await _record_attempt(workspace, source, run_id, attempt, outcome, error.http_status, 0)
            delay = settings.collect_backoff_base * 2 ** (attempt - 1) * random.uniform(0.5, 1.5)
            delay = max(delay, error.retry_after or 0)
            exhausted = attempt > settings.collect_max_retries or time.monotonic() + delay > deadline
            if not error.retryable or exhausted:
                raise
            await asyncio.sleep(delay)
        else:
            await _record_attempt(workspace, source, run_id, attempt, "OK", 200, len(page.items))
            return page


async def _record_attempt(
    workspace: Workspace,
    source: Source,
    run_id: uuid.UUID,
    attempt: int,
    outcome: str,
    http_status: int | None,
    items: int,
) -> None:
    metrics.COLLECT_ATTEMPTS.labels(outcome).inc()
    async with transaction() as session:
        session.add(
            FetchAttempt(
                workspace_id=workspace.id,
                source_id=source.id,
                run_id=run_id,
                attempt_no=attempt,
                outcome=outcome,
                http_status=http_status,
                items=items,
                at=workspace_now(workspace),
            )
        )


async def _store_page(
    page: Page,
    workspace_id: uuid.UUID,
    source_id: uuid.UUID,
    high_water: int,
    job_id: uuid.UUID | None,
    owner: str,
) -> RunResult:
    result = RunResult()
    async with transaction() as session:
        workspace = await session.get_one(Workspace, workspace_id)
        source = await session.get_one(Source, source_id)
        deliveries = []
        for item in page.items:
            try:
                event = EventIn.model_validate(item.payload)
            except ValidationError:
                result.invalid += 1
                continue
            if event.source_id != source.source_key:
                result.invalid += 1
                continue
            deliveries.append(Delivery(event, replayed=item.position <= high_water))
        await ingest(session, workspace, source, deliveries)
        result.items = len(deliveries)
        checkpoint = await session.scalar(
            select(Checkpoint).where(Checkpoint.source_id == source_id).with_for_update()
        )
        if checkpoint is None:
            checkpoint = Checkpoint(workspace_id=workspace_id, source_id=source_id, high_water=0)
            session.add(checkpoint)
        checkpoint.high_water = max([checkpoint.high_water, *(i.position for i in page.items)])
        checkpoint.cursor = page.next_cursor
        if deliveries:
            checkpoint.watermark_at = max(d.event.occurred_at for d in deliveries)
        if job_id:
            await jobs.extend(session, job_id, owner)
    if result.invalid:
        log(logger, "collect.invalid_items", level=logging.WARNING, count=result.invalid)
    return result


async def _finish(
    workspace_id: uuid.UUID,
    source_id: uuid.UUID,
    run_id: uuid.UUID,
    error: FetchError | None,
    job_id: uuid.UUID | None,
    owner: str,
) -> None:
    async with transaction() as session:
        workspace = await lock_workspace(session, workspace_id)
        source = await session.get_one(Source, source_id, with_for_update=True)
        now = workspace_now(workspace)
        source.last_attempt_at = now
        if error is None:
            source.last_success_at = now
            source.last_error_code = source.last_http_status = source.outage_since = None
            await incidents.mark_source_recovered(session, source, now)
        else:
            source.last_error_code = error.code
            source.last_http_status = error.http_status
            source.outage_since = source.outage_since or now
            unauthorized = error.code == "UNAUTHORIZED"
            if unauthorized:
                source.collection_state = CollectionState.PAUSED
            code = "COLLECT_UNAUTHORIZED" if unauthorized else "COLLECT_UNAVAILABLE"
            await incidents.report_source_outage(session, workspace, source, code, run_id, now)
        await jobs.enqueue(session, workspace_id, jobs.EVALUATE, {}, dedupe_key="evaluate")
        if job_id:
            await jobs.complete(session, [job_id], owner)
    log(logger, "collect.finished", source=source.source_key, error=error.code if error else None)
