"""Background worker. Run as ``python -m app.workers.worker``."""

import asyncio
import logging
import os
import signal
import socket
import time
import uuid

from prometheus_client import start_http_server

from app.core import metrics
from app.core.config import get_settings
from app.core.logging import log, setup_logging, trace_id_var
from app.persistence.db import dispose_engine, transaction
from app.persistence.models import Job
from app.services import collector, jobs, outbox, processing
from app.services.jobs import LeaseLost
from app.workers.health import beat

logger = logging.getLogger(__name__)
OWNER = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"


async def run_event_batch(owner: str = OWNER) -> int:
    async with transaction() as session:
        batch = await jobs.claim(session, jobs.PROCESS_EVENT, owner, get_settings().worker_batch_size)
    if not batch:
        return 0
    try:
        await _process(batch, owner)
    except LeaseLost:
        log(logger, "job.lease_lost", level=logging.WARNING, count=len(batch))
    except Exception:
        if len(batch) == 1:
            await _fail(batch[0], owner)
        else:
            # One bad event must not block the others: repeat them one by one.
            log(logger, "job.batch_split", level=logging.WARNING, count=len(batch))
            for job in batch:
                try:
                    await _process([job], owner)
                except LeaseLost:
                    continue
                except Exception:
                    await _fail(job, owner)
    return len(batch)


async def _process(batch: list[Job], owner: str) -> None:
    started = time.perf_counter()
    async with transaction() as session:
        await processing.process_payloads(session, batch[0].workspace_id, [job.payload for job in batch])
        await jobs.complete(session, [job.id for job in batch], owner)
    metrics.JOBS.labels(jobs.PROCESS_EVENT, "done").inc(len(batch))
    metrics.JOB_SECONDS.labels(jobs.PROCESS_EVENT).observe(time.perf_counter() - started)


async def run_single(kind: str, owner: str = OWNER) -> int:
    async with transaction() as session:
        batch = await jobs.claim(session, kind, owner, 1)
    for job in batch:
        try:
            if kind == jobs.COLLECT:
                await collector.collect(uuid.UUID(job.payload["source_id"]), job_id=job.id, owner=owner)
            else:
                async with transaction() as session:
                    await processing.evaluate_deadlines(session, job.workspace_id)
                    await jobs.complete(session, [job.id], owner)
            metrics.JOBS.labels(kind, "done").inc()
        except LeaseLost:
            log(logger, "job.lease_lost", level=logging.WARNING, kind=kind)
        except Exception:
            await _fail(job, owner)
    return len(batch)


async def run_outbox() -> int:
    async with transaction() as session:
        return await outbox.dispatch(session)


async def _fail(job: Job, owner: str) -> None:
    logger.exception("job.failed", extra={"fields": {"kind": job.kind, "job_id": str(job.id)}})
    metrics.JOBS.labels(job.kind, "failed").inc()
    async with transaction() as session:
        await jobs.fail(session, job.id, owner, "PROCESSING_FAILED")


async def run_until_idle(owner: str = OWNER) -> None:
    """Drain everything that is due, in the order collect, process, evaluate, notify."""
    while True:
        done = await run_single(jobs.COLLECT, owner)
        done += await run_event_batch(owner)
        if not done:
            done += await run_single(jobs.EVALUATE, owner)
        done += await run_outbox()
        if not done:
            return


async def _lane(name: str, stop: asyncio.Event, *steps: object) -> None:
    while not stop.is_set():
        trace_id_var.set(uuid.uuid4().hex[:16])
        done = 0
        try:
            for step in steps:
                done += await step()  # type: ignore[operator]
            beat(name)  # only after success, so a lane that keeps failing becomes unhealthy
        except Exception:
            logger.exception("worker.lane_error")
            await asyncio.sleep(2)
        if not done:
            try:
                await asyncio.wait_for(stop.wait(), get_settings().worker_poll_seconds)
            except TimeoutError:
                continue


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    start_http_server(settings.metrics_port)
    stop = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(name, stop.set)
    log(logger, "worker.started", owner=OWNER)
    # Reading remote logs has its own lane so that a slow source cannot delay processing.
    await asyncio.gather(
        _lane("processing", stop, run_event_batch, lambda: run_single(jobs.EVALUATE), run_outbox),
        _lane("collecting", stop, lambda: run_single(jobs.COLLECT)),
    )
    await dispose_engine()
    log(logger, "worker.stopped")


if __name__ == "__main__":
    asyncio.run(main())
