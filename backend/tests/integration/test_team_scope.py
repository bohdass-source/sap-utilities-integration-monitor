"""What a business user may learn about the work of other teams: nothing, on any path."""

import asyncio
import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.main import create_app
from app.persistence.db import transaction
from app.persistence.models import IdempotencyKey, Incident, Membership, User, Workspace
from tests.integration.conftest import PASSWORD, Client, Feed, Login, Seed, drain
from tests.integration.test_reliability import push

REASON = "Interne Ursache, geklärt mit Erika Muster, Tel. 0431 5551234"
SIMILAR = {"question": "Welche ähnlichen Fälle wurden bereits gelöst?"}


@pytest.fixture
async def team_feed(quick: str, feed: Feed) -> Feed:
    """The demo accounts of an administrator and of one business team in an empty workspace."""
    async with transaction() as session:
        for name, role, team in (
            ("admin", "ADMIN", None),
            ("fachbereich", "FACHBEREICH", "Marktkommunikation"),
        ):
            user_id = await session.scalar(select(User.id).where(User.username == name))
            session.add(
                Membership(
                    workspace_id=feed.workspace_id,
                    user_id=user_id,
                    role=role,
                    team=team,
                    is_active=True,
                    version=1,
                )
            )
    return feed


def failing(feed: Feed, number: int, event_id: str, at: str = "08:00", **fields: Any) -> dict[str, Any]:
    known = {
        "process_id": f"PROC-{number}",
        "process_type": "Lieferantenwechsel",
        "operation_id": f"OP-{number}",
        "message_id": f"M-{event_id}",
        "technical_status": "FAILED",
        "error_code": "MALO_AMBIGUOUS",
        "http_status": 422,
    }
    return feed.event(event_id, "MALO_IDENT_REQUEST", at, **(known | fields))


async def deliver(login: Login, feed: Feed, *events: dict[str, Any]) -> None:
    sender = await login(None)
    for event in events:
        assert (await push(sender, feed, event)).status_code == 202
    await drain()


async def change(client: Client, incident: str, command: str, **body: Any) -> httpx.Response:
    version = (await client.ok(f"/incidents/{incident}"))["incident"]["version"]
    return await client.command(
        "POST", f"/incidents/{incident}/{command}", {**body, "expected_version": version}
    )


async def by_process(client: Client) -> dict[str, str]:
    items = (await client.ok("/incidents", status="ACTIVE", page_size=100))["items"]
    return {item["process_id"]: item["incident_key"] for item in items}


async def test_solved_cases_of_another_team_stay_hidden(team_feed: Feed, login: Login) -> None:
    await deliver(login, team_feed, failing(team_feed, 1, "E1"), failing(team_feed, 2, "E2"))
    admin = await login("admin", team_feed.key)
    business = await login("fachbereich", team_feed.key)
    keys = await by_process(admin)
    await change(admin, keys["PROC-1"], "assign", team="Datenmanagement")
    await change(admin, keys["PROC-2"], "assign", team="Marktkommunikation")
    corrected = {"technical_status": "COMPLETED", "error_code": None, "http_status": 200}
    await deliver(login, team_feed, failing(team_feed, 1, "E3", "08:30", **corrected))
    for target in ("ACKNOWLEDGED", "RESOLVED", "CLOSED"):
        done = await change(
            admin,
            keys["PROC-1"],
            "transition",
            target=target,
            reason=REASON,
            resolution_kind="CLOSED_WITHOUT_RECOVERY" if target == "CLOSED" else None,
        )
        assert done.status_code == 200, done.text
    async with transaction() as session:  # only a proven solution counts as a similar case
        incident = await session.scalar(
            select(Incident).where(
                Incident.workspace_id == team_feed.workspace_id, Incident.incident_key == keys["PROC-1"]
            )
        )
        assert incident
        incident.resolution_kind = "FIXED"
    path = f"/incidents/{keys['PROC-2']}/explain"
    seen_by_admin = (await admin.command("POST", path, SIMILAR)).text
    assert keys["PROC-1"] in seen_by_admin
    assert "Muster" not in seen_by_admin, "free text of a person is not repeated in another case"
    assert keys["PROC-1"] not in (await business.command("POST", path, SIMILAR)).text


async def test_false_alarm_is_no_solved_case(team_feed: Feed, login: Login) -> None:
    await deliver(login, team_feed, failing(team_feed, 1, "E1"), failing(team_feed, 2, "E2"))
    admin = await login("admin", team_feed.key)
    keys = await by_process(admin)
    closed = await change(
        admin, keys["PROC-1"], "transition", target="CLOSED", reason=REASON, resolution_kind="FALSE_ALARM"
    )
    assert closed.status_code == 200, closed.text
    answer = await admin.command("POST", f"/incidents/{keys['PROC-2']}/explain", SIMILAR)
    assert keys["PROC-1"] not in answer.text


async def test_earlier_episode_of_another_team_is_not_listed(team_feed: Feed, login: Login) -> None:
    await deliver(login, team_feed, failing(team_feed, 1, "E1"))
    admin = await login("admin", team_feed.key)
    first = (await by_process(admin))["PROC-1"]
    await change(admin, first, "assign", team="Datenmanagement")
    await change(admin, first, "transition", target="CLOSED", reason=REASON, resolution_kind="FALSE_ALARM")
    async with transaction() as session:
        workspace = await session.get_one(Workspace, team_feed.workspace_id)
        workspace.demo_now = datetime(2026, 1, 15, 13, tzinfo=UTC)
    await deliver(login, team_feed, failing(team_feed, 1, "E2", "12:30"))
    second = (await by_process(admin))["PROC-1"]
    assert second != first
    await change(admin, second, "assign", team="Marktkommunikation")
    business = await login("fachbereich", team_feed.key)
    assert first in json.dumps((await admin.ok(f"/incidents/{second}"))["episodes"])
    assert first not in json.dumps((await business.ok(f"/incidents/{second}"))["episodes"])


async def test_process_counts_only_visible_incidents(team_feed: Feed, login: Login) -> None:
    other = failing(team_feed, 1, "E2", "08:05", operation_id="OP-X", error_code="SOMETHING_NEW")
    await deliver(login, team_feed, failing(team_feed, 1, "E1"), other)
    admin = await login("admin", team_feed.key)
    items = (await admin.ok("/incidents"))["items"]
    assert len(items) == 2
    await change(admin, items[0]["incident_key"], "assign", team="Marktkommunikation")
    await change(admin, items[1]["incident_key"], "assign", team="Datenmanagement")
    business = await login("fachbereich", team_feed.key)
    detail = await business.ok("/processes/PROC-1")
    assert detail["process"]["open_incidents"] == len(detail["incidents"]) == 1
    assert (await admin.ok("/processes/PROC-1"))["process"]["open_incidents"] == 2
    for path in ("/processes", "/messages"):
        assert (await business.ok(path, team="Datenmanagement"))["total"] == 0, path
        assert (await admin.ok(path, team="Datenmanagement"))["total"] > 0, path


async def test_shared_message_shows_no_foreign_process(team_feed: Feed, login: Login) -> None:
    shared = {"message_id": "M-SHARED"}
    await deliver(
        login,
        team_feed,
        failing(team_feed, 1, "E1", **shared),
        failing(team_feed, 2, "E2", "07:00", **shared),
    )
    admin = await login("admin", team_feed.key)
    keys = await by_process(admin)
    await change(admin, keys["PROC-1"], "assign", team="Marktkommunikation")
    await change(admin, keys["PROC-2"], "assign", team="Datenmanagement")
    [message] = (await admin.ok("/messages"))["items"]
    assert "PROC-2" in json.dumps((await admin.ok(f"/messages/{message['id']}"))["observations"])
    business = await login("fachbereich", team_feed.key)
    visible = await business.get(f"/messages/{message['id']}")
    assert "PROC-2" not in visible.text


async def test_nobody_is_assigned_an_incident_they_cannot_see(team_feed: Feed, login: Login) -> None:
    await deliver(login, team_feed, failing(team_feed, 1, "E1"))
    admin = await login("admin", team_feed.key)
    key = (await by_process(admin))["PROC-1"]
    people = (await admin.ok(f"/incidents/{key}"))["assignees"]
    person = next(p["id"] for p in people if p["role"] == "FACHBEREICH")
    refused = await change(admin, key, "assign", team="Datenmanagement", assignee_id=person)
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "ASSIGNEE_OUTSIDE_TEAM"
    accepted = await change(admin, key, "assign", team="Marktkommunikation", assignee_id=person)
    assert accepted.status_code == 200, accepted.text


async def test_closed_incident_takes_no_business_confirmation(team_feed: Feed, login: Login) -> None:
    await deliver(login, team_feed, failing(team_feed, 1, "E1"))
    admin = await login("admin", team_feed.key)
    key = (await by_process(admin))["PROC-1"]
    await change(admin, key, "assign", team="Marktkommunikation")
    await change(admin, key, "transition", target="CLOSED", reason=REASON, resolution_kind="FALSE_ALARM")
    business = await login("fachbereich", team_feed.key)
    answer = await change(business, key, "comments", text="Ergebnis geprüft", business_confirmation=True)
    assert answer.status_code == 409
    assert answer.json()["error"]["code"] == "INCIDENT_CLOSED"


async def test_stored_request_does_not_help_to_guess_a_password(seed_quick: Seed, login: Login) -> None:
    admin = await login("admin", await seed_quick())
    key = uuid.uuid4().hex
    body = {
        "username": f"u-{key[:8]}",
        "display_name": "Neue Person",
        "password": "Sommer2026!abc",
        "role": "IT_SUPPORT",
    }
    created = await admin.command("POST", "/users", body, **{"Idempotency-Key": key})
    assert created.status_code == 201
    async with transaction() as session:
        stored = await session.scalar(select(IdempotencyKey.request_hash).where(IdempotencyKey.key == key))
    guess = json.dumps(["user:create", body | {"team": None}], sort_keys=True)
    assert stored != hashlib.sha256(guess.encode()).hexdigest()
    again = await admin.command("POST", "/users", body, **{"Idempotency-Key": key})
    assert again.json() == created.json()


async def test_same_user_name_at_the_same_time(seed_quick: Seed, login: Login) -> None:
    admin = await login("admin", await seed_quick())
    body = {
        "username": f"p-{uuid.uuid4().hex[:8]}",
        "display_name": "Neue Person",
        "password": "temporary-test-1",
        "role": "IT_SUPPORT",
    }
    answers = await asyncio.gather(*(admin.command("POST", "/users", body) for _ in range(4)))
    assert sorted(a.status_code for a in answers) == [201, 409, 409, 409]


async def test_demo_accounts_do_not_work_without_demo_mode(
    isolated: str, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_session = await login("nord-admin", isolated)
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    transport = httpx.ASGITransport(create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as client:
        for body in ({}, {"workspace": isolated}):
            account = {"username": "nord-admin", "password": PASSWORD}
            answer = await client.post("/auth/login", json=account | body)
            assert answer.status_code == 401, answer.text
        cookies = dict(open_session.cookies)
        assert (await client.get("/auth/me", cookies=cookies)).status_code == 401


async def test_nul_characters_are_refused_everywhere(quick: str, login: Login) -> None:
    client = await login("support")
    for path in ("/incidents?q=%00", "/processes?q=a%00b", "/incidents/a%00b", "/runbooks/search?q=%00"):
        assert (await client.get(path)).status_code in (400, 422), path
    key = (await client.ok("/processes/PROC-2026-00482"))["incidents"][0]["incident_key"]
    explained = await client.command("POST", f"/incidents/{key}/explain", {"question": "Warum\0 blockiert?"})
    assert explained.status_code == 422
    anonymous = await login(None)
    refused = await anonymous.post("/auth/login", json={"username": "a\0b", "password": "wrong-password"})
    assert refused.status_code == 422
