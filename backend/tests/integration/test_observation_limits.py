"""A missing reply is only called missing while every source that could deliver it was really observed."""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, update

from app.adapters.base import Page, RawItem
from app.core.config import get_settings
from app.persistence.db import transaction
from app.persistence.models import Deadline, InboxEvent, Job, Observation, RejectedEntry, Source, Workspace
from app.services import collector, jobs, processing, rejected, sources
from app.services.freshness import NEVER
from app.workers import scheduler, worker
from tests.integration.conftest import Feed, drain, incidents_of, process_of
from tests.integration.test_reliability import client, count, push, request

__all__ = ["client"]
type Script = Callable[..., None]


def reply(feed: Feed, event_id: str = "EV-R", at: str = "11:35", **fields: Any) -> dict[str, Any]:
    known = {
        "process_id": "PROC-T-1",
        "operation_id": "OP-T-1",
        "correlation_id": "CORR-T-1",
        "message_id": f"MSG-{event_id}",
        "business_outcome": "IDENTIFIED",
        "malo_id_present": True,
    }
    return feed.event(event_id, "MALO_IDENT_RESPONSE", at, **{**known, **fields})


def at(hour: int, minute: int) -> datetime:
    return datetime(2026, 1, 15, hour, minute, tzinfo=UTC)


async def clock(feed: Feed, now: datetime) -> None:
    async with transaction() as session:
        (await session.get_one(Workspace, feed.workspace_id)).demo_now = now


async def deadlines(feed: Feed) -> dict[str, str]:
    async with transaction() as session:
        rows = await session.scalars(select(Deadline).where(Deadline.workspace_id == feed.workspace_id))
        return {row.start_event_id: row.state for row in rows}


async def source_of(feed: Feed) -> Source:
    async with transaction() as session:
        return await session.get_one(Source, feed.source_id)


async def exhaust(feed: Feed) -> None:
    """Run every job, including all repetitions."""
    for _ in range(get_settings().job_max_attempts + 1):
        await drain()
        async with transaction() as session:
            await session.execute(
                update(Job)
                .where(Job.workspace_id == feed.workspace_id, Job.status == "PENDING")
                .values(run_at=func.now())
            )
    await drain()


async def open_jobs(feed: Feed) -> list[str]:
    async with transaction() as session:
        rows = await session.scalars(
            select(Job.kind).where(Job.workspace_id == feed.workspace_id, Job.status != "DONE")
        )
        return list(rows)


async def as_adapter(feed: Feed, adapter: str) -> None:
    async with transaction() as session:
        await session.execute(update(Source).where(Source.id == feed.source_id).values(adapter=adapter))


@pytest.fixture(autouse=True)
async def empty_queue() -> None:
    """The queue is shared by all tests of the session."""
    await drain()


@pytest.fixture
def pages(monkeypatch: pytest.MonkeyPatch) -> Script:
    def answer(*answers: Page) -> None:
        remaining = list(answers)

        class Scripted:
            async def fetch_page(self, cursor: str | None, high_water: int) -> Page:
                return remaining.pop(0)

        @asynccontextmanager
        async def build(workspace: Workspace, source: Source) -> AsyncIterator[Scripted]:
            yield Scripted()

        monkeypatch.setattr(collector, "build_adapter", build)

    return answer


async def test_reply_that_cannot_be_processed_keeps_the_deadline_undecided(
    client: httpx.AsyncClient, feed: Feed, monkeypatch: pytest.MonkeyPatch
) -> None:
    await push(client, feed, request(feed, at="11:30"))
    await drain()
    assert await deadlines(feed) == {"EV-1": "BREACHED"}

    await clock(feed, at(12, 30))
    other = {"process_id": "P-2", "operation_id": "OP-T-2", "correlation_id": "C-2"}
    await push(client, feed, request(feed, "EV-2", at="12:10") | other)
    await push(client, feed, reply(feed, at="12:12", **other))
    async with transaction() as session:
        event = select(InboxEvent.id).where(
            InboxEvent.workspace_id == feed.workspace_id, InboxEvent.event_id == "EV-R"
        )
        poison = str(await session.scalar(event))
    original = processing.process_payloads

    async def broken(session: Any, workspace_id: Any, payloads: Any) -> Any:
        if any(p.get("inbox_id") == poison for p in payloads):
            raise RuntimeError("cannot be processed")
        return await original(session, workspace_id, payloads)

    monkeypatch.setattr(processing, "process_payloads", broken)
    await exhaust(feed)
    async with transaction() as session:
        dead = select(func.count()).where(Job.workspace_id == feed.workspace_id, Job.status == "DEAD")
        assert await session.scalar(dead) == 1
        await jobs.enqueue(session, feed.workspace_id, jobs.EVALUATE, {}, dedupe_key="evaluate")
    await drain()
    assert (await deadlines(feed))["EV-2"] == "OBSERVATION_GAP"
    assert len(await incidents_of(feed.workspace_id)) == 1

    monkeypatch.undo()
    async with transaction() as session:
        await jobs.requeue_dead(session)
    await drain()
    assert (await deadlines(feed))["EV-2"] == "MET"


async def test_silent_push_source_is_not_trusted_until_its_heartbeat(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    await clock(feed, at(10, 0))
    await push(client, feed, request(feed, at="10:00"))
    await drain()
    await clock(feed, at(10, 16))
    await scheduler.tick()
    await drain()
    assert await deadlines(feed) == {"EV-1": "OBSERVATION_GAP"}
    assert await incidents_of(feed.workspace_id) == []

    anonymous = await client.post("/events/heartbeat")
    assert anonymous.status_code == 401
    alive = await client.post("/events/heartbeat", headers={"Authorization": f"Bearer {feed.token}"})
    assert alive.status_code == 204
    await scheduler.tick()
    await drain()
    assert await deadlines(feed) == {"EV-1": "BREACHED"}


async def test_unreadable_entry_limits_deadlines_until_it_is_acknowledged(feed: Feed, pages: Script) -> None:
    bad = reply(feed) | {"business_outcome": "CONFIRMED_V2"}
    pages(Page([RawItem(1, request(feed, at="11:30")), RawItem(2, bad)]))
    result = await collector.collect(feed.source_id)
    await drain()
    assert (result.items, result.invalid) == (1, 1)
    assert await deadlines(feed) == {"EV-1": "OBSERVATION_GAP"}
    assert await incidents_of(feed.workspace_id) == []
    async with transaction() as session:
        [entry] = await session.scalars(
            select(RejectedEntry).where(RejectedEntry.workspace_id == feed.workspace_id)
        )
    assert entry.error == "business_outcome: enum"
    assert "CONFIRMED_V2" not in f"{entry.reference} {entry.error}"
    assert entry.occurred_at == at(11, 35)

    assert await sources.acknowledge_rejected(feed.key, feed.source_key) == 1
    await drain()
    assert await deadlines(feed) == {"EV-1": "BREACHED"}


@pytest.mark.parametrize("bad", [{"occurred_at": "0001-01-01T00:00:00+01:00"}, {"error": "a\u0000b"}])
async def test_extreme_values_neither_block_a_source_nor_crash_the_intake(
    client: httpx.AsyncClient, feed: Feed, pages: Script, bad: dict[str, Any]
) -> None:
    pages(Page([RawItem(1, request(feed)), RawItem(2, request(feed, "EV-2") | bad)]))
    result = await collector.collect(feed.source_id)
    assert (result.items, result.invalid, result.error) == (1, 1, None)
    assert await count(InboxEvent, feed.workspace_id) == 1
    assert (await push(client, feed, request(feed, "EV-3") | bad)).status_code == 422


@pytest.mark.parametrize("field", ["source_version", "message_version"])
async def test_versions_beyond_the_column_range_are_rejected(
    client: httpx.AsyncClient, feed: Feed, field: str
) -> None:
    assert (await push(client, feed, request(feed) | {field: 2**31})).status_code == 422
    assert (await push(client, feed, request(feed) | {field: 2**31 - 1})).status_code == 202


async def test_time_that_passes_while_pages_are_read_is_not_observed(
    feed: Feed, monkeypatch: pytest.MonkeyPatch
) -> None:
    await clock(feed, at(11, 44))
    await as_adapter(feed, "demo")

    class Slow:
        async def fetch_page(self, cursor: str | None, high_water: int) -> Page:
            await clock(feed, at(11, 46))  # the deadline passes, a reply of 11:44:30 is not on this page
            return Page([RawItem(1, request(feed, at="11:30"))])

    @asynccontextmanager
    async def build(workspace: Workspace, source: Source) -> AsyncIterator[Slow]:
        yield Slow()

    monkeypatch.setattr(collector, "build_adapter", build)
    await collector.collect(feed.source_id)
    await drain()
    assert (await source_of(feed)).last_success_at == at(11, 44)
    assert await incidents_of(feed.workspace_id) == []


async def test_reply_source_that_was_not_read_keeps_the_deadline_undecided(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    token = await sources.create_source(feed.key, "nb-01", "NB", "NB", "push")
    assert token
    partner = replace(feed, token=token, source_key="nb-01")
    old = {"process_id": "PROC-OLD", "operation_id": "OP-OLD", "correlation_id": "C-OLD"}
    await push(client, feed, request(feed, "O1", "08:50") | old)
    await push(client, partner, reply(partner, "O2", "08:55", **old))
    await drain()
    async with transaction() as session:
        await session.execute(
            update(Source)
            .where(Source.workspace_id == feed.workspace_id, Source.source_key == "nb-01")
            .values(last_success_at=at(9, 0))
        )
    await push(client, feed, request(feed, at="11:30"))
    await drain()
    assert (await deadlines(feed))["EV-1"] == "OBSERVATION_GAP"
    assert await incidents_of(feed.workspace_id) == []

    version = (await process_of(feed.workspace_id, "PROC-T-1")).version
    for _ in range(3):
        await scheduler.tick()
        await drain()
    assert (await process_of(feed.workspace_id, "PROC-T-1")).version == version

    await push(client, partner, reply(partner))
    await drain()
    assert (await deadlines(feed))["EV-1"] == "MET"
    assert await incidents_of(feed.workspace_id) == []


async def test_file_proves_nothing_after_its_newest_event(
    feed: Feed, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "import_dir", tmp_path)
    await sources.create_source(feed.key, "file-01", "Datei", "TEST", "jsonl")
    lines = [request(feed, at="09:00"), request(feed, "EV-2", "09:03") | {"process_id": "P-2"}]
    path = tmp_path / "events.jsonl"
    path.write_text("\n".join(json.dumps(line | {"source_id": "file-01"}) for line in lines))
    await sources.import_file(feed.key, "file-01", path.name)
    await drain()
    assert await incidents_of(feed.workspace_id) == []

    # A line that cannot be read may be the reply, until a corrected copy of the file is imported.
    lines.append(request(feed, "EV-3", "09:40") | {"process_id": "P-3", "operation_id": "OP-3"})
    broken = [json.dumps(line | {"source_id": "file-01"}) for line in lines]
    path.write_text("\n".join([*broken, '{"occurred_at": "2026-01-15T09:05:00Z"}']))
    await sources.import_file(feed.key, "file-01", path.name)
    await drain()
    assert await incidents_of(feed.workspace_id) == []
    path.write_text("\n".join([*broken, json.dumps(reply(feed, at="09:05") | {"source_id": "file-01"})]))
    await sources.import_file(feed.key, "file-01", path.name)
    await drain()
    states = await deadlines(feed)
    assert states["EV-1"] == "MET"
    assert "BREACHED" not in {states["EV-1"], states["EV-3"]}


async def test_paused_source_can_be_resumed(feed: Feed, pages: Script) -> None:
    await as_adapter(feed, "demo")
    pages(Page([RawItem(1, {})]), Page([RawItem(1, request(feed, at="11:30"))]))
    async with transaction() as session:
        await session.execute(
            update(Source).where(Source.id == feed.source_id).values(collection_state="PAUSED")
        )
    assert (await collector.collect(feed.source_id)).items == 0
    await sources.resume(feed.key, feed.source_key)
    await drain()
    assert (await source_of(feed)).collection_state == "ACTIVE"
    with pytest.raises(RuntimeError, match="no source"):
        await sources.resume(feed.key, "other")


async def test_source_without_configuration_is_visible_and_comes_back(
    feed: Feed, monkeypatch: pytest.MonkeyPatch
) -> None:
    await as_adapter(feed, "cloud_integration")
    async with transaction() as session:
        await jobs.enqueue_collect(session, await session.get_one(Source, feed.source_id))
    await exhaust(feed)
    source = await source_of(feed)
    assert (source.collection_state, source.last_error_code) == ("NOT_CONFIGURED", "ADAPTER_NOT_CONFIGURED")
    assert await open_jobs(feed) == []

    async with transaction() as session:
        await session.execute(
            update(Workspace)
            .where(Workspace.id == feed.workspace_id)
            .values(clock_mode="system", demo_now=None)
        )
    await scheduler.tick()
    assert await open_jobs(feed) == []
    assert (await source_of(feed)).collection_state == "NOT_CONFIGURED"
    monkeypatch.setattr(get_settings(), "cpi_live_enabled", True)
    async with transaction() as session:
        await session.execute(update(Source).where(Source.id == feed.source_id).values(last_attempt_at=None))
    await scheduler.tick()
    assert (await source_of(feed)).collection_state == "ACTIVE"
    async with transaction() as session:
        await session.execute(update(Job).where(Job.workspace_id == feed.workspace_id).values(status="DONE"))
        await session.execute(
            update(Source).where(Source.id == feed.source_id).values(collection_state="PAUSED")
        )


async def test_unexpected_error_becomes_an_incident_instead_of_a_dead_job(
    feed: Feed, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken:
        async def fetch_page(self, cursor: str | None, high_water: int) -> Page:
            raise KeyError("secret-token")

    @asynccontextmanager
    async def build(workspace: Workspace, source: Source) -> AsyncIterator[Broken]:
        yield Broken()

    monkeypatch.setattr(collector, "build_adapter", build)
    assert (await collector.collect(feed.source_id)).error == "UNEXPECTED_ERROR"
    assert (await source_of(feed)).last_error_code == "UNEXPECTED_ERROR"
    assert [i.rule_code for i in await incidents_of(feed.workspace_id)] == ["COLLECT_UNAVAILABLE"]


async def test_repeated_outage_does_not_invalidate_the_loaded_version(feed: Feed, pages: Script) -> None:
    bad = Page([], "1")
    pages(bad, bad, bad, bad)
    assert (await collector.collect(feed.source_id)).error == "CURSOR_LOOP"
    [first] = await incidents_of(feed.workspace_id)
    pages(bad, bad)
    await collector.collect(feed.source_id)
    [second] = await incidents_of(feed.workspace_id)
    assert second.version == first.version
    assert second.occurrence_count == first.occurrence_count + 1


async def test_failed_job_gives_way_to_its_successor(feed: Feed) -> None:
    async def enqueue() -> None:
        async with transaction() as session:
            await jobs.enqueue(session, feed.workspace_id, jobs.EVALUATE, {}, dedupe_key="evaluate")

    await enqueue()
    async with transaction() as session:
        [job] = await jobs.claim(session, jobs.EVALUATE, "worker", 1)
    await enqueue()
    async with transaction() as session:
        await jobs.fail(session, job.id, "worker", "PROCESSING_FAILED")
    async with transaction() as session:
        rows = await session.scalars(
            select(Job.status).where(Job.workspace_id == feed.workspace_id).order_by(Job.seq)
        )
        assert list(rows) == ["DONE", "PENDING"]
    await drain()


async def test_dead_jobs_with_the_same_task_can_be_requeued(feed: Feed) -> None:
    async with transaction() as session:
        for key in ("evaluate", "evaluate", None):
            session.add(
                Job(
                    workspace_id=feed.workspace_id,
                    kind=jobs.EVALUATE,
                    payload={},
                    status="DEAD",
                    attempts=5,
                    dedupe_key=key,
                )
            )
            await session.flush()
        assert await jobs.requeue_dead(session) == 2
        rows = await session.scalars(
            select(Job.status).where(Job.workspace_id == feed.workspace_id).order_by(Job.seq)
        )
        assert list(rows) == ["DONE", "PENDING", "PENDING"]
    await drain()


async def test_worker_records_a_missing_observation_only_once(client: httpx.AsyncClient, feed: Feed) -> None:
    await push(client, feed, request(feed))
    await worker.run_until_idle()
    assert await count(Observation, feed.workspace_id) == 1


@pytest.fixture
async def import_lines(feed: Feed, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(get_settings(), "import_dir", tmp_path)
    await sources.create_source(feed.key, "file-01", "Datei", "TEST", "jsonl")

    async def load(*lines: dict[str, Any] | str) -> None:
        text = [v if isinstance(v, str) else json.dumps(v | {"source_id": "file-01"}) for v in lines]
        (tmp_path / "events.jsonl").write_text("\n".join(text))
        await sources.import_file(feed.key, "file-01", "events.jsonl")
        await drain()

    return load


async def test_line_without_a_time_may_belong_to_the_oldest_request(feed: Feed, import_lines: Any) -> None:
    later = request(feed, "EV-2", "09:40") | {"process_id": "P-2", "operation_id": "OP-2"}
    await import_lines(request(feed, at="09:00"), "{ broken", later)
    assert (await deadlines(feed))["EV-1"] == "OBSERVATION_GAP"
    assert await incidents_of(feed.workspace_id) == []


async def test_file_without_any_readable_line_still_counts(feed: Feed, import_lines: Any) -> None:
    await import_lines("[" * 15_000)
    async with transaction() as session:
        [entry] = await session.scalars(
            select(RejectedEntry).where(RejectedEntry.workspace_id == feed.workspace_id)
        )
    assert entry.occurred_at == NEVER
    assert entry.error == "INVALID_JSON"


async def test_same_line_of_the_next_export_is_a_new_entry(feed: Feed, import_lines: Any) -> None:
    def day(hour: str, number: int) -> list[Any]:
        own = {"process_id": f"P-{number}", "operation_id": f"OP-{number}", "correlation_id": f"C-{number}"}
        broken = {"occurred_at": f"2026-01-15T{hour}:05:00Z", "number": number}
        after = request(feed, f"N-{number}", f"{hour}:40") | {k: f"{v}-N" for k, v in own.items()}
        return [request(feed, f"D-{number}", f"{hour}:00") | own, json.dumps(broken), after]

    await import_lines(*day("08", 1))
    assert await sources.acknowledge_rejected(feed.key, "file-01") == 1
    await import_lines(*day("08", 1))  # the same content again stays checked
    async with transaction() as session:
        assert await rejected.open_references(session, (await _file(session, feed)).id) == set()
    await import_lines(*day("10", 2))
    assert (await deadlines(feed))["D-2"] == "OBSERVATION_GAP"


async def _file(session: Any, feed: Feed) -> Source:
    source = await session.scalar(
        select(Source).where(Source.workspace_id == feed.workspace_id, Source.source_key == "file-01")
    )
    assert isinstance(source, Source)
    return source


async def test_entry_without_a_time_on_a_later_page_limits_the_whole_reading(
    feed: Feed, pages: Script
) -> None:
    pages(
        Page([RawItem(1, request(feed, at="11:30"))], next_cursor="2"),
        Page([RawItem(2, {"event_id": "EV-R"})]),
    )
    await collector.collect(feed.source_id)
    await drain()
    assert await deadlines(feed) == {"EV-1": "OBSERVATION_GAP"}
    assert await incidents_of(feed.workspace_id) == []


async def test_proven_breach_says_nothing_about_another_wait(feed: Feed, pages: Script) -> None:
    pages(Page([RawItem(1, request(feed, at="11:00"))]))
    await collector.collect(feed.source_id)
    await drain()
    assert await deadlines(feed) == {"EV-1": "BREACHED"}
    late = {"operation_id": "OP-0", "correlation_id": "C-0", "message_id": "M-0"}
    unreadable = reply(feed, at="10:55", **late) | {"business_outcome": "CONFIRMED_V2"}
    pages(Page([RawItem(2, request(feed, "EV-0", "10:50") | late), RawItem(3, unreadable)]))
    await collector.collect(feed.source_id)
    await drain()
    assert await deadlines(feed) == {"EV-1": "BREACHED", "EV-0": "OBSERVATION_GAP"}


@pytest.mark.parametrize("copy", ["changed", "completed", "moved"])
async def test_line_that_is_still_unreadable_keeps_its_limit(
    feed: Feed, import_lines: Any, copy: str
) -> None:
    first = request(feed, at="09:00")
    later = request(feed, "EV-2", "11:40") | {"process_id": "P-2", "operation_id": "OP-2"}
    await import_lines(first, later, "{ broken")
    assert await deadlines(feed) == {"EV-1": "OBSERVATION_GAP", "EV-2": "OBSERVATION_GAP"}
    if copy == "changed":
        await import_lines(first, later, "{ broken, still")
    elif copy == "completed":
        await import_lines(first, later, "{ broken\n")
    else:
        await import_lines(first, later, later | {"event_id": "EV-3"}, "{ broken, still")
    assert (await deadlines(feed))["EV-1"] == "OBSERVATION_GAP"
    assert await incidents_of(feed.workspace_id) == []


async def test_next_export_does_not_settle_the_unreadable_line_of_the_last_one(
    feed: Feed, import_lines: Any
) -> None:
    broken = {"occurred_at": "2026-01-15T08:05:00Z"}
    await import_lines(request(feed, at="08:00"), json.dumps(broken))
    next_day = request(feed, "EV-2", "10:00") | {"process_id": "P-2", "operation_id": "OP-2"}
    end = request(feed, "EV-3", "11:55") | {"process_id": "P-3", "operation_id": "OP-3"}
    await import_lines(next_day, json.dumps(broken | {"occurred_at": "2026-01-15T10:05:00Z"}), end)
    states = await deadlines(feed)
    assert (states["EV-1"], states["EV-2"]) == ("OBSERVATION_GAP", "OBSERVATION_GAP")
    assert await incidents_of(feed.workspace_id) == []


async def test_older_event_on_a_later_page_moves_the_limit_of_the_first_reading(
    feed: Feed, pages: Script
) -> None:
    later = request(feed, "EV-2", "11:30") | {"process_id": "P-2", "operation_id": "OP-2"}
    pages(
        Page([RawItem(1, {"event_id": "EV-R"}), RawItem(2, later)], next_cursor="2"),
        Page([RawItem(3, request(feed, at="09:00"))]),
    )
    await collector.collect(feed.source_id)
    await drain()
    assert await deadlines(feed) == {"EV-1": "OBSERVATION_GAP", "EV-2": "OBSERVATION_GAP"}
    assert await incidents_of(feed.workspace_id) == []
    async with transaction() as session:
        [entry] = await session.scalars(
            select(RejectedEntry).where(RejectedEntry.workspace_id == feed.workspace_id)
        )
    assert entry.occurred_at == at(9, 0)
