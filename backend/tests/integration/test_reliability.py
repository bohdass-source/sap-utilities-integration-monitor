"""Delivery guarantees: concurrency, crashes, leases, checkpoints and the outbox."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, update

from app.core.config import get_settings
from app.core.security import hash_token
from app.persistence.db import transaction
from app.persistence.models import (
    Checkpoint,
    FetchAttempt,
    InboxEvent,
    Job,
    Notification,
    Observation,
    OutboxMessage,
    Source,
    Workspace,
)
from app.services import collector, jobs, outbox, processing
from app.workers import worker
from tests.integration.conftest import Feed, drain, incidents_of, new_feed, process_of


@pytest.fixture
async def client(app: Any) -> Any:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test/api/v1") as http:
        yield http


async def push(client: httpx.AsyncClient, feed: Feed, event: dict[str, Any]) -> httpx.Response:
    return await client.post("/events", json=event, headers={"Authorization": f"Bearer {feed.token}"})


def request(feed: Feed, event_id: str = "EV-1", at: str = "11:55", **fields: Any) -> dict[str, Any]:
    return feed.event(
        event_id,
        "MALO_IDENT_REQUEST",
        at,
        process_id="PROC-T-1",
        process_type="MaLo-ID-Ermittlung",
        operation_id="OP-T-1",
        correlation_id="CORR-T-1",
        message_id=f"MSG-{event_id}",
        **fields,
    )


def failure(feed: Feed, event_id: str, at: str, attempt: int = 1) -> dict[str, Any]:
    return feed.event(
        event_id,
        "STAMMDATEN_SUBMIT",
        at,
        process_id="PROC-T-2",
        process_type="Stammdatenänderung",
        operation_id="OP-T-2",
        message_id=f"MSG-{event_id}",
        technical_status="FAILED",
        business_outcome="VALIDATION_REJECTED",
        error_code="MAPPING_FIELD_INVALID",
        http_status=422,
        attempt_no=attempt,
    )


async def count(model: Any, workspace_id: uuid.UUID) -> int:
    async with transaction() as session:
        statement = select(func.count()).select_from(model).where(model.workspace_id == workspace_id)
        return await session.scalar(statement) or 0


async def test_parallel_duplicates_have_one_effect(client: httpx.AsyncClient, feed: Feed) -> None:
    answers = await asyncio.gather(*(push(client, feed, request(feed)) for _ in range(12)))
    assert sorted(a.status_code for a in answers) == [200] * 11 + [202]
    await drain()
    assert await count(InboxEvent, feed.workspace_id) == 1
    assert await count(Observation, feed.workspace_id) == 1
    async with transaction() as session:
        redelivered = await session.scalar(
            select(InboxEvent.redelivery_count).where(InboxEvent.workspace_id == feed.workspace_id)
        )
    assert redelivered == 11


async def test_parallel_conflicting_versions_keep_the_first(client: httpx.AsyncClient, feed: Feed) -> None:
    assert (await push(client, feed, request(feed, http_status=200))).status_code == 202
    answers = await asyncio.gather(*(push(client, feed, request(feed, http_status=500)) for _ in range(5)))
    assert {a.status_code for a in answers} == {409}
    await drain()
    [incident] = await incidents_of(feed.workspace_id)
    assert (incident.rule_code, incident.occurrence_count) == ("EVENT_CONFLICT", 1)


async def test_same_event_id_in_two_workspaces_stays_separate(client: httpx.AsyncClient, feed: Feed) -> None:
    other = await new_feed()
    for target in (feed, other):
        assert (await push(client, target, request(target))).status_code == 202
    await drain()
    first = await process_of(feed.workspace_id, "PROC-T-1")
    second = await process_of(other.workspace_id, "PROC-T-1")
    assert first.id != second.id


async def test_parallel_failures_open_one_incident(client: httpx.AsyncClient, feed: Feed) -> None:
    for number in range(1, 5):
        await push(client, feed, failure(feed, f"EV-{number}", f"11:0{number}", number))
    await asyncio.gather(*(worker.run_until_idle(f"worker-{n}") for n in range(4)))
    [incident] = await incidents_of(feed.workspace_id)
    assert (incident.occurrence_count, incident.source_retry_count) == (4, 3)
    assert await count(OutboxMessage, feed.workspace_id) == 1
    assert await count(Notification, feed.workspace_id) == 1


async def test_crash_after_the_effect_but_before_the_commit(
    client: httpx.AsyncClient, feed: Feed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The effect and the acknowledgement share a transaction, so a crash leaves neither."""
    await push(client, feed, failure(feed, "EV-1", "11:01"))

    async def crash(*_: Any, **__: Any) -> None:
        raise asyncio.CancelledError

    with monkeypatch.context() as patch:
        patch.setattr(jobs, "complete", crash)
        with pytest.raises(asyncio.CancelledError):
            await worker.run_event_batch("dying-worker")
    assert await incidents_of(feed.workspace_id) == []

    # Still leased: nobody else may touch it before the lease runs out.
    assert await worker.run_event_batch("second-worker") == 0
    async with transaction() as session:
        await session.execute(
            update(Job)
            .where(Job.workspace_id == feed.workspace_id, Job.status == "LEASED")
            .values(lease_until=func.now() - timedelta(seconds=1))
        )
    assert await worker.run_event_batch("second-worker") == 1
    assert len(await incidents_of(feed.workspace_id)) == 1


async def test_worker_that_lost_its_lease_cannot_commit(client: httpx.AsyncClient, feed: Feed) -> None:
    await push(client, feed, failure(feed, "EV-1", "11:01"))
    async with transaction() as session:
        [slow] = await jobs.claim(session, jobs.PROCESS_EVENT, "slow", 1)
    async with transaction() as session:
        await session.execute(
            update(Job).where(Job.id == slow.id).values(lease_until=func.now() - timedelta(seconds=1))
        )
    assert await worker.run_event_batch("fast") == 1

    async def finish_late() -> None:
        async with transaction() as session:
            await processing.process_payloads(session, feed.workspace_id, [slow.payload])
            await jobs.complete(session, [slow.id], "slow")

    with pytest.raises(jobs.LeaseLost):
        await finish_late()
    [incident] = await incidents_of(feed.workspace_id)
    assert incident.occurrence_count == 1


async def test_job_that_kills_every_worker_ends_as_dead(client: httpx.AsyncClient, feed: Feed) -> None:
    await push(client, feed, request(feed))
    async with transaction() as session:
        await session.execute(
            update(Job)
            .where(Job.workspace_id == feed.workspace_id)
            .values(
                status="LEASED",
                attempts=get_settings().job_max_attempts,
                lease_until=func.now() - timedelta(seconds=1),
            )
        )
    await drain()
    async with transaction() as session:
        job = await session.scalar(select(Job).where(Job.workspace_id == feed.workspace_id))
    assert job
    assert (job.status, job.last_error) == ("DEAD", "LEASE_EXPIRED")


async def test_one_broken_event_does_not_block_the_batch(
    client: httpx.AsyncClient, feed: Feed, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(1, 4):
        await push(client, feed, failure(feed, f"EV-{number}", f"11:0{number}", number))
    async with transaction() as session:
        broken = await session.scalar(
            select(InboxEvent.id).where(
                InboxEvent.workspace_id == feed.workspace_id, InboxEvent.event_id == "EV-2"
            )
        )
    original = processing.process_payloads

    async def fragile(session: Any, workspace_id: uuid.UUID, payloads: list[dict[str, Any]]) -> None:
        if any(p.get("inbox_id") == str(broken) for p in payloads):
            raise RuntimeError("broken event")
        await original(session, workspace_id, payloads)

    monkeypatch.setattr(processing, "process_payloads", fragile)
    await worker.run_event_batch()
    [incident] = await incidents_of(feed.workspace_id)
    assert incident.occurrence_ids == ["EV-1", "EV-3"]
    async with transaction() as session:
        waiting = await session.scalar(
            select(Job).where(
                Job.workspace_id == feed.workspace_id, Job.kind == jobs.PROCESS_EVENT, Job.status == "PENDING"
            )
        )
    assert waiting
    assert waiting.last_error == "PROCESSING_FAILED"
    assert waiting.run_at > datetime.now(UTC)


async def test_outbox_repeat_creates_no_second_notification(client: httpx.AsyncClient, feed: Feed) -> None:
    await push(client, feed, failure(feed, "EV-1", "11:01"))
    await drain()
    async with transaction() as session:
        await session.execute(
            update(OutboxMessage)
            .where(OutboxMessage.workspace_id == feed.workspace_id)
            .values(dispatched_at=None)
        )
    async with transaction() as session:
        assert await outbox.dispatch(session) == 1
    assert await count(Notification, feed.workspace_id) == 1


async def test_reply_before_request_is_adopted(client: httpx.AsyncClient, feed: Feed) -> None:
    reply = feed.event(
        "EV-2",
        "MALO_IDENT_RESPONSE",
        "11:58",
        correlation_id="CORR-T-1",
        business_outcome="IDENTIFIED",
        malo_id_present=True,
    )
    await push(client, feed, reply)
    await drain()
    async with transaction() as session:
        state = await session.scalar(
            select(Observation.link_state).where(Observation.workspace_id == feed.workspace_id)
        )
    assert state == "PENDING"
    await push(client, feed, request(feed))
    await drain()
    process = await process_of(feed.workspace_id, "PROC-T-1")
    assert process.business_status == "COMPLETED"


async def test_repeated_event_after_closing_opens_no_episode(client: httpx.AsyncClient, feed: Feed) -> None:
    from app.domain.enums import IncidentStatus, ResolutionKind, Role
    from app.services import incidents
    from app.services.audit import SYSTEM

    await push(client, feed, failure(feed, "EV-1", "11:01"))
    await drain()
    async with transaction() as session:
        incident = (await incidents_of(feed.workspace_id))[0]
        incident = await session.merge(incident)
        await incidents.transition(
            session,
            incident,
            target=IncidentStatus.CLOSED,
            role=Role.ADMIN,
            actor=SYSTEM,
            now=datetime(2026, 1, 15, 11, 30, tzinfo=UTC),
            reason="Nachweislich ein Fehlalarm.",
            kind=ResolutionKind.FALSE_ALARM,
        )
    assert (await push(client, feed, failure(feed, "EV-1", "11:01"))).status_code == 200
    # Another fact from before the decision belongs to the closed episode.
    await push(client, feed, failure(feed, "EV-0", "11:00"))
    await drain()
    assert len(await incidents_of(feed.workspace_id)) == 1
    await push(client, feed, failure(feed, "EV-9", "11:45", 2))
    await drain()
    episodes = await incidents_of(feed.workspace_id)
    assert [e.episode_no for e in episodes] == [1, 2]
    assert episodes[1].previous_incident_id == episodes[0].id


# --- reading remote logs --------------------------------------------------------------------------


class Pages:
    """Scripted source: every entry is a page or an error."""

    def __init__(self, feed: Feed, script: list[Any]) -> None:
        self.feed, self.script, self.calls = feed, script, 0

    async def fetch_page(self, cursor: str | None, high_water: int) -> Any:
        self.calls += 1
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


@pytest.fixture
def scripted(feed: Feed, monkeypatch: pytest.MonkeyPatch) -> Any:
    from contextlib import asynccontextmanager

    from app.adapters.base import Page, RawItem

    def install(*steps: Any) -> Pages:
        adapter = Pages(feed, list(steps))

        @asynccontextmanager
        async def build(*_: Any) -> Any:
            yield adapter

        monkeypatch.setattr(collector, "build_adapter", build)
        return adapter

    def page(*numbers: int, more: bool = False) -> Page:
        items = [RawItem(n, request(feed, f"EV-{n}", f"10:{n:02d}")) for n in numbers]
        return Page(items, str(numbers[-1]) if more else None)

    install.page = page  # type: ignore[attr-defined]
    return install


async def attempts(feed: Feed) -> list[tuple[int, str]]:
    async with transaction() as session:
        rows = await session.execute(
            select(FetchAttempt.attempt_no, FetchAttempt.outcome)
            .where(FetchAttempt.workspace_id == feed.workspace_id)
            .order_by(FetchAttempt.recorded_at, FetchAttempt.attempt_no)
        )
        return [(a, b) for a, b in rows]


async def test_crash_between_pages_resumes_without_a_second_effect(feed: Feed, scripted: Any) -> None:
    scripted(scripted.page(1, 2, more=True), asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await collector.collect(feed.source_id)
    async with transaction() as session:
        checkpoint = await session.scalar(select(Checkpoint).where(Checkpoint.source_id == feed.source_id))
        source = await session.get_one(Source, feed.source_id)
    assert checkpoint
    assert checkpoint.high_water == 2
    assert source.last_success_at is None, "an interrupted run is no complete reading"

    scripted(scripted.page(1, 2, 3))  # the overlap window delivers known entries again
    result = await collector.collect(feed.source_id)
    assert result.error is None
    assert await count(InboxEvent, feed.workspace_id) == 3
    async with transaction() as session:
        redelivered = await session.scalar(
            select(func.sum(InboxEvent.redelivery_count)).where(InboxEvent.workspace_id == feed.workspace_id)
        )
    assert redelivered == 0, "re-reading the overlap is no redelivery by the source"


async def test_reading_stops_after_three_repeats(feed: Feed, scripted: Any) -> None:
    from app.adapters.base import FetchError

    adapter = scripted(*(FetchError("UNAVAILABLE", 503, retryable=True) for _ in range(10)))
    result = await collector.collect(feed.source_id)
    assert result.error == "UNAVAILABLE"
    assert adapter.calls == 4
    assert await attempts(feed) == [(n, "RETRYABLE") for n in range(1, 5)]
    [incident] = await incidents_of(feed.workspace_id)
    assert incident.rule_code == "COLLECT_UNAVAILABLE"


@pytest.mark.parametrize(("status", "code"), [(401, "UNAUTHORIZED"), (403, "UNAUTHORIZED")])
async def test_denied_reading_is_never_repeated(feed: Feed, scripted: Any, status: int, code: str) -> None:
    from app.adapters.base import FetchError

    adapter = scripted(FetchError(code, status))
    await collector.collect(feed.source_id)
    assert adapter.calls == 1
    async with transaction() as session:
        assert (await session.get_one(Source, feed.source_id)).collection_state == "PAUSED"
    # A paused source is not asked again until a person requests it.
    assert (await collector.collect(feed.source_id)).items == 0
    assert adapter.calls == 1


async def test_second_outage_run_updates_the_same_incident(feed: Feed, scripted: Any) -> None:
    from app.adapters.base import FetchError

    for _ in range(3):
        scripted(FetchError("UNEXPECTED_STATUS", 500))
        await collector.collect(feed.source_id)
    [incident] = await incidents_of(feed.workspace_id)
    assert incident.occurrence_count == 3
    scripted(scripted.page(1))
    await collector.collect(feed.source_id)
    [incident] = await incidents_of(feed.workspace_id)
    assert incident.recovered_at is not None
    assert incident.status == "OPEN", "a person confirms the recovery"


async def test_invalid_entries_are_skipped_and_endless_paging_ends(feed: Feed, scripted: Any) -> None:
    from app.adapters.base import Page, RawItem

    foreign = request(feed, "EV-8") | {"source_id": "someone-else"}
    scripted(Page([RawItem(1, {"nonsense": True}), RawItem(2, foreign)]))
    result = await collector.collect(feed.source_id)
    assert (result.items, result.invalid) == (0, 2)
    scripted(scripted.page(3, more=True), scripted.page(3, more=True))
    assert (await collector.collect(feed.source_id)).error == "CURSOR_LOOP"


# --- service credentials --------------------------------------------------------------------------


async def test_event_endpoint_needs_the_token_of_this_source(client: httpx.AsyncClient, feed: Feed) -> None:
    event = request(feed)
    assert (await client.post("/events", json=event)).status_code == 401
    wrong = await client.post("/events", json=event, headers={"Authorization": "Bearer nope"})
    assert wrong.status_code == 401
    foreign = await push(client, feed, event | {"source_id": "sim-lf-01"})
    assert foreign.status_code == 403
    assert (await push(client, feed, event | {"extra": 1})).status_code == 422
    assert await count(InboxEvent, feed.workspace_id) == 0
    async with transaction() as session:
        source = await session.get_one(Source, feed.source_id)
    assert source.token_hash == hash_token(feed.token)
    assert feed.token not in str(source.token_hash)


async def test_sensitive_error_text_is_cleaned_before_storage(client: httpx.AsyncClient, feed: Feed) -> None:
    event = failure(feed, "EV-1", "11:01") | {
        "error": "MaLo 51238696780, Kontakt kim.muster@example.org, token=abc123secret"
    }
    await push(client, feed, event)
    await drain()
    async with transaction() as session:
        payload = await session.scalar(
            select(InboxEvent.payload).where(InboxEvent.workspace_id == feed.workspace_id)
        )
        text = await session.scalar(
            select(Observation.error_text).where(Observation.workspace_id == feed.workspace_id)
        )
    for stored in (str(payload), str(text)):
        for secret in ("51238696780", "kim.muster", "abc123secret"):
            assert secret not in stored


async def test_import_reports_lines_and_is_repeatable(feed: Feed, tmp_path: Any) -> None:
    import json

    from app.adapters.jsonl import ImportRejected
    from app.services import sources
    from app.services.ingestion import IngestResult

    settings = get_settings()
    original = settings.import_dir
    settings.import_dir = tmp_path
    try:
        await sources.create_source(feed.key, "file-01", "Datei", "TEST", "jsonl")
        good = request(feed) | {"source_id": "file-01"}
        lines = [json.dumps(good), "{broken", json.dumps(good | {"event_id": "EV-2", "http_status": 7})]
        (tmp_path / "events.jsonl").write_text("\n".join(lines), encoding="utf-8")
        totals, errors = await sources.import_file(feed.key, "file-01", "events.jsonl")
        assert totals[IngestResult.ACCEPTED] == 1
        assert [(e.line, e.code) for e in errors] == [(2, "INVALID_JSON"), (3, "INVALID_EVENT")]
        totals, _ = await sources.import_file(feed.key, "file-01", "events.jsonl")
        assert (totals[IngestResult.ACCEPTED], totals[IngestResult.DUPLICATE]) == (0, 1)
        with pytest.raises(ImportRejected):
            await sources.import_file(feed.key, "file-01", "../../../etc/hosts")
    finally:
        settings.import_dir = original


async def test_deadline_uses_the_policy_valid_at_the_start(client: httpx.AsyncClient, feed: Feed) -> None:
    from app.persistence.models import Deadline, PolicyVersion

    async with transaction() as session:
        session.add(
            PolicyVersion(
                workspace_id=feed.workspace_id,
                version=2,
                warn_after_seconds=60,
                breach_after_seconds=120,
                escalate_after_seconds=180,
                valid_from=datetime(2026, 1, 15, 11, 56, tzinfo=UTC),
                note="Neue Testregel",
            )
        )
    await push(client, feed, request(feed, at="11:55"))
    await drain()
    async with transaction() as session:
        deadline = await session.scalar(select(Deadline).where(Deadline.workspace_id == feed.workspace_id))
        assert deadline
        assert deadline.breach_at - deadline.started_at == timedelta(minutes=15)
        workspace = await session.get_one(Workspace, feed.workspace_id)
        assert workspace.demo_now
