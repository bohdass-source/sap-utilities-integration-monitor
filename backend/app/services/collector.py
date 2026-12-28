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
from datetime import datetime

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from app.adapters.base import FetchError, Page, SourceAdapter
from app.adapters.registry import build_adapter
from app.core import metrics
from app.core.clock import workspace_now
from app.core.config import get_settings
from app.core.logging import log
from app.domain.enums import CollectionState
from app.domain.events import EventIn, describe, reported_time
from app.persistence.db import transaction
from app.persistence.models import Checkpoint, FetchAttempt, Source, Workspace
from app.services import incidents, jobs, rejected
from app.services.ingestion import Delivery, ingest
from app.services.processing import lock_workspace

logger = logging.getLogger(__name__)
# Reading again does not help until a person has fixed the cause: "source resume" or "Erneut prüfen".
PAUSING = ("UNAUTHORIZED", "INVALID_PAGE", "INVALID_JSON", "UNTRUSTED_NEXT_LINK")


@dataclass
class RunResult:
    items: int = 0
    invalid: int = 0
    error: str | None = None


async def collect(source_id: uuid.UUID, *, job_id: uuid.UUID | None = None, owner: str = "") -> RunResult:
    run_id = uuid.uuid4()
    async with transaction() as session:
        source = await session.get_one(Source, source_id)
        workspace = await session.get_one(Workspace, source.workspace_id)
        checkpoint = await session.scalar(select(Checkpoint).where(Checkpoint.source_id == source_id))
        high_water = checkpoint.high_water if checkpoint else 0
        # What happens while the pages are on their way is not covered by this run.
        read_until = workspace_now(workspace)
    if source.collection_state != CollectionState.ACTIVE:
        async with transaction() as session:
            if job_id:
                await jobs.complete(session, [job_id], owner)
        return RunResult()

    result = RunResult()
    failure: FetchError | None = None
    try:
        async with build_adapter(workspace, source) as adapter:
            await _read_pages(adapter, result, workspace, source, high_water, run_id, job_id, owner)
    except FetchError as error:
        failure = error
        result.error = error.code
    except (jobs.LeaseLost, DBAPIError):
        raise  # the job is repeated by its new owner, or as soon as the database answers again
    except Exception:
        # An unexpected answer must become visible at the source instead of ending as a dead job.
        logger.exception("collect.unexpected_error")
        failure = FetchError("UNEXPECTED_ERROR")
        result.error = failure.code
    await _finish(workspace.id, source_id, run_id, failure, read_until, job_id, owner)
    return result


async def _read_pages(
    adapter: SourceAdapter,
    result: RunResult,
    workspace: Workspace,
    source: Source,
    high_water: int,
    run_id: uuid.UUID,
    job_id: uuid.UUID | None,
    owner: str,
) -> None:
    cursor: str | None = None
    for _ in range(get_settings().collect_max_pages):
        page = await _fetch_with_retry(adapter, cursor, high_water, workspace, source, run_id)
        stored = await _store_page(page, workspace.id, source.id, high_water, job_id, owner)
        result.items += stored.items
        result.invalid += stored.invalid
        if page.next_cursor is None:
            return
        if page.next_cursor == cursor:
            raise FetchError("CURSOR_LOOP")
        cursor = page.next_cursor
    raise FetchError("PAGE_LIMIT")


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
        deliveries: list[Delivery] = []
        refused: list[rejected.Rejected] = []
        unreadable = await rejected.open_references(session, source_id)
        readable_again: list[str] = []
        for item in page.items:
            try:
                event = EventIn.model_validate(item.payload)
                problem = "" if event.source_id == source.source_key else "source_id: mismatch"
            except ValidationError as error:
                problem = describe(error)
            if problem:
                reference = rejected.reference_of(item.position, item.payload)
                refused.append(rejected.Rejected(reference, problem, reported_time(item.payload)))
                continue
            deliveries.append(Delivery(event, replayed=item.position <= high_water))
            if unreadable:
                readable_again.append(rejected.reference_of(item.position, item.payload))
        await ingest(session, workspace, source, deliveries)
        result.items, result.invalid = len(deliveries), len(refused)
        first_seen = min((d.event.occurred_at for d in deliveries), default=workspace_now(workspace))
        await rejected.record(session, source, refused, oldest=source.last_success_at or first_seen)
        await rejected.settle(session, source_id, unreadable.intersection(readable_again))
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
    read_until: datetime,
    job_id: uuid.UUID | None,
    owner: str,
) -> None:
    async with transaction() as session:
        workspace = await lock_workspace(session, workspace_id)
        source = await session.get_one(Source, source_id, with_for_update=True)
        now = workspace_now(workspace)
        source.last_attempt_at = now
        if error is None:
            source.last_success_at = max(source.last_success_at or read_until, read_until)
            source.last_error_code = source.last_http_status = source.outage_since = None
            await incidents.mark_source_recovered(session, source, now)
        elif error.code == "ADAPTER_NOT_CONFIGURED":
            source.last_error_code = error.code
            source.collection_state = CollectionState.NOT_CONFIGURED
        else:
            source.last_error_code = error.code
            source.last_http_status = error.http_status
            source.outage_since = source.outage_since or now
            if error.code in PAUSING:
                source.collection_state = CollectionState.PAUSED
            code = "COLLECT_UNAUTHORIZED" if error.code == "UNAUTHORIZED" else "COLLECT_UNAVAILABLE"
            await incidents.report_source_outage(session, workspace, source, code, run_id, now)
        await jobs.enqueue(session, workspace_id, jobs.EVALUATE, {}, dedupe_key="evaluate")
        if job_id:
            await jobs.complete(session, [job_id], owner)
    log(logger, "collect.finished", source=source.source_key, error=error.code if error else None)
