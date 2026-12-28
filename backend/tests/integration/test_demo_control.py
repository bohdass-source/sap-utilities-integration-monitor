"""Setting up and continuing the simulation: interrupted, repeated, at the same time and without simulator."""

import asyncio
import uuid

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select, text

from app import cli
from app.adapters.base import FetchError, Page
from app.adapters.demo import DemoAdapter
from app.api import demo as demo_api
from app.core.config import get_settings
from app.persistence.db import transaction
from app.persistence.models import Workspace
from app.services import seeding, sources, verify
from simulator.model import SEED
from tests.integration.conftest import PASSWORD, Client, Login, Seed, drain

MAIN = "/processes/PROC-2026-00482"


async def differences(key: str) -> list[str]:
    async with transaction() as session:
        workspace_id = await session.scalar(select(Workspace.id).where(Workspace.key == key))
        assert workspace_id
        return verify.compare(verify.load_expected("quick"), await verify.snapshot(session, workspace_id))


async def advance(client: Client, step: int, scenario: str = "MAIN") -> httpx.Response:
    return await client.command("POST", f"/demo/scenarios/{scenario}/advance", {"expected_step": step})


class Interrupted(Exception):
    pass


@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("position", [1, 2, 3, 4])
async def test_interrupted_seed_can_be_repeated(position: int, before: bool) -> None:
    key, calls = f"i-{uuid.uuid4().hex[:8]}", 0

    async def interrupted(_: uuid.UUID) -> None:
        nonlocal calls
        calls += 1
        if calls == position and before:
            raise Interrupted
        await drain()
        if calls == position:
            raise Interrupted

    with pytest.raises(Interrupted):
        await seeding.seed("quick", SEED, key, interrupted)
    assert await seeding.seed("quick", SEED, key, drain) == "SEEDED"
    assert await differences(key) == []


async def test_two_seeds_at_the_same_time() -> None:
    key = f"p-{uuid.uuid4().hex[:8]}"
    results = await asyncio.gather(*(seeding.seed("quick", SEED, key, drain) for _ in range(2)))
    assert sorted(results) == ["ALREADY_SEEDED", "SEEDED"]
    assert await differences(key) == []


async def test_two_people_advance_one_step_only_once(seed_quick: Seed, login: Login) -> None:
    key = await seed_quick()
    first, second = await login("admin", key), await login("admin", key)
    answers = await asyncio.gather(advance(first, 1), advance(second, 1))
    assert sorted(a.status_code for a in answers) == [200, 409]
    async with transaction() as session:
        workspace = await session.scalar(select(Workspace).where(Workspace.key == key))
        assert workspace
        assert workspace.demo_releases == ["MAIN:1"]


async def test_missing_simulator_is_named(
    seed_quick: Seed, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await login("admin", await seed_quick())

    def refuse(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(
        demo_api,
        "simulator_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(refuse), base_url="http://simulator"),
    )
    for answer in (await admin.get("/demo/scenarios"), await advance(admin, 1)):
        assert answer.status_code == 503
        assert answer.json()["error"]["code"] == "SIMULATOR_UNAVAILABLE"
    assert (await admin.ok(MAIN))["demo_release"] is None


async def test_step_that_could_not_be_read_arrives_with_the_next_one(
    seed_quick: Seed, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await login("admin", await seed_quick())

    async def fail(*_: object) -> Page:
        raise FetchError("UNAVAILABLE", 503)

    with monkeypatch.context() as patch:
        patch.setattr(DemoAdapter, "fetch_page", fail)
        assert (await advance(admin, 1)).status_code == 200
        await drain()
    assert (await advance(admin, 2)).status_code == 200
    await drain()
    assert (await admin.ok(MAIN))["process"]["business_status"] == "COMPLETED"


async def test_step_leaves_other_kinds_of_sources_alone(seed_quick: Seed, login: Login) -> None:
    key = await seed_quick()
    await sources.create_source(key, "partner-01", "Partner", "OTHER", "push")
    admin = await login("admin", key)
    assert (await advance(admin, 1)).status_code == 200
    await drain()
    shown = await admin.ok("/interfaces")
    assert shown["dead_jobs"] == 0
    assert (await admin.ok("/incidents", source="partner-01"))["total"] == 0


async def test_new_demo_password_applies_after_the_next_seed(
    seed_quick: Seed, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = await seed_quick()
    changed = "another-test-password"
    monkeypatch.setattr(get_settings(), "demo_user_password", SecretStr(changed))
    try:
        await seeding.seed("quick", SEED, key, drain)
        assert (await (await login("admin", key, changed)).get("/auth/me")).status_code == 200
    finally:
        monkeypatch.undo()
        await seeding.seed("quick", SEED, key, drain)
    assert (await (await login("admin", key, PASSWORD)).get("/auth/me")).status_code == 200


async def test_verify_refuses_the_expectations_of_another_profile(
    seed_quick: Seed, capsys: pytest.CaptureFixture[str]
) -> None:
    key = await seed_quick()
    options = cli.parser().parse_args(["demo", "verify", "--profile", "isolated", "--workspace", key])
    assert await options.run(options) == 5
    assert "holds profile quick" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("change", "part"),
    [
        ("UPDATE messages SET technical_status = 'COMPLETED'", "message_statuses"),
        ("UPDATE deadlines SET state = 'MET'", "overdue_replies"),
        ("UPDATE deadlines SET breached_at = NULL", "violated_deadlines"),
        ("UPDATE incidents SET owner_team = 'IT-Support'", "incident missing"),
    ],
)
async def test_verify_notices_wrong_values_behind_the_figures(
    seed_quick: Seed, change: str, part: str
) -> None:
    key = await seed_quick()
    assert await differences(key) == []
    async with transaction() as session:
        workspace_id = await session.scalar(select(Workspace.id).where(Workspace.key == key))
        await session.execute(text(f"{change} WHERE workspace_id = :id"), {"id": workspace_id})
    assert any(line.startswith(part) for line in await differences(key))
