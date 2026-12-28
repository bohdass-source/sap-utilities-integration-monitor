"""Command line and scheduler, the way an operator uses them."""

import getpass
import json
import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update

from app import cli
from app.core.clock import system_now
from app.core.config import get_settings
from app.persistence.db import transaction
from app.persistence.models import Job, Session, Workspace
from app.services import jobs
from app.workers import scheduler
from tests.integration.conftest import Feed, Login, Seed, drain


async def run(*arguments: str) -> int:
    options = cli.parser().parse_args(arguments)
    code: int = await options.run(options)
    return code


async def test_seed_verify_and_show(capsys: pytest.CaptureFixture[str]) -> None:
    key = f"cli-{uuid.uuid4().hex[:8]}"
    assert await run("demo", "seed", "--profile", "quick", "--workspace", key, "--inline-worker") == 0
    assert await run("demo", "verify", "--profile", "quick", "--workspace", key) == 0
    assert "OK: workspace" in capsys.readouterr().out
    assert await run("demo", "show", "PROC-2026-00482", "--workspace", key) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["status"] == "FAILED"
    assert shown["http_status"] == 422
    assert shown["error"] == "Missing Marktlokations-ID"
    assert shown["retry_count"] == 3
    assert shown["monitor_sends"] == 0
    assert len(shown["incidents"]) == 1
    assert await run("demo", "show", "PROC-NONE", "--workspace", key) == 2


async def test_verify_refuses_a_changed_or_missing_workspace(
    seed_quick: Seed, login: Login, capsys: pytest.CaptureFixture[str]
) -> None:
    key = await seed_quick()
    client = await login("admin", key)
    assert (
        await client.command("POST", "/demo/scenarios/MAIN/advance", {"expected_step": 1})
    ).status_code == 200
    await drain()
    assert await run("demo", "verify", "--profile", "quick", "--workspace", key) == 3
    assert await run("demo", "verify", "--profile", "quick", "--workspace", "nothing-here") == 2
    assert "was changed by a user" in capsys.readouterr().out


async def test_source_tokens_are_shown_once_and_rotate(
    feed: Feed, login: Login, capsys: pytest.CaptureFixture[str]
) -> None:
    assert await run("source", "rotate-token", feed.source_key, "--workspace", feed.key) == 0
    token = capsys.readouterr().out.strip().split(": ")[1]
    client = await login(None)
    event = feed.event("EV-1", "MALO_IDENT_REQUEST", "11:59", process_id="P-1")
    old = await client.post("/events", json=event, headers={"Authorization": f"Bearer {feed.token}"})
    new = await client.post("/events", json=event, headers={"Authorization": f"Bearer {token}"})
    assert (old.status_code, new.status_code) == (401, 202)


async def test_first_administrator_without_demo_data(monkeypatch: pytest.MonkeyPatch, login: Login) -> None:
    key, name = f"real-{uuid.uuid4().hex[:8]}", f"owner-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(getpass, "getpass", lambda _: "short")
    with pytest.raises(RuntimeError, match="12 characters"):
        await run("admin", "create", name, "--workspace", key)
    monkeypatch.setattr(getpass, "getpass", lambda _: "a-long-test-password")
    assert await run("admin", "create", name, "--workspace", key) == 0
    client = await login(name, key, "a-long-test-password")
    me = await client.ok("/auth/me")
    assert (me["role"], me["simulation"], me["clock_mode"]) == ("ADMIN", False, "system")
    assert (await client.ok("/incidents"))["total"] == 0


async def test_scheduler_finds_due_deadlines_and_only_enqueues(feed: Feed, login: Login) -> None:
    from tests.integration.conftest import incidents_of

    client = await login(None)
    event = feed.event(
        "EV-1",
        "MALO_IDENT_REQUEST",
        "11:55",
        process_id="P-1",
        process_type="MaLo-ID-Ermittlung",
        operation_id="OP-1",
    )
    sent = await client.post("/events", json=event, headers={"Authorization": f"Bearer {feed.token}"})
    assert sent.status_code == 202
    await drain()
    assert await incidents_of(feed.workspace_id) == []
    async with transaction() as session:
        workspace = await session.get_one(Workspace, feed.workspace_id)
        assert workspace.demo_now
        workspace.demo_now += timedelta(hours=1)
    # The source has not been heard since, so nothing may be called overdue yet.
    await scheduler.tick()
    await scheduler.tick()
    async with transaction() as session:
        queued = await session.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.workspace_id == feed.workspace_id, Job.status == "PENDING")
        )
    assert queued == 1
    await drain()
    later = event | {"event_id": "EV-2", "process_id": "P-2", "operation_id": "OP-2"}
    later["occurred_at"] = "2026-01-15T12:59:00Z"
    await client.post("/events", json=later, headers={"Authorization": f"Bearer {feed.token}"})
    await drain()
    [incident] = await incidents_of(feed.workspace_id)
    assert incident.rule_code == "REPLY_MISSING_IDENT"
    assert incident.escalated


async def test_cleanup_keeps_business_history(quick: str, login: Login) -> None:
    from app.persistence.models import AuditEvent

    await login("audit")
    async with transaction() as session:
        audit_before = await session.scalar(select(func.count()).select_from(AuditEvent))
        await session.execute(
            update(Job).where(Job.status == "DONE").values(finished_at=system_now() - timedelta(days=8))
        )
        expired = await session.scalar(select(Session.id).limit(1))
        await session.execute(
            update(Session).where(Session.id == expired).values(expires_at=system_now() - timedelta(days=8))
        )
    await scheduler.cleanup()
    async with transaction() as session:
        assert await session.scalar(select(func.count()).select_from(AuditEvent)) == audit_before
        assert await session.scalar(select(func.count()).select_from(Job).where(Job.status == "DONE")) == 0
        assert await session.get(Session, expired) is None


async def test_dead_jobs_are_visible_and_can_be_requeued(
    feed: Feed, capsys: pytest.CaptureFixture[str]
) -> None:
    async with transaction() as session:
        session.add(
            Job(workspace_id=feed.workspace_id, kind=jobs.EVALUATE, payload={}, status="DEAD", attempts=5)
        )
    assert await run("jobs", "status") == 0
    assert "DEAD" in capsys.readouterr().out
    assert await run("jobs", "requeue-dead") == 0
    await drain()
    async with transaction() as session:
        job: Any = await session.scalar(select(Job).where(Job.workspace_id == feed.workspace_id))
    assert job.status == "DONE"
    assert get_settings().demo_mode
