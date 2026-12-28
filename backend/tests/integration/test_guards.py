"""Safeguards that no other test notices when somebody removes them."""

import asyncio
import csv
import io
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update

from app.adapters.base import Page, RawItem
from app.core.config import get_settings
from app.core.security import hash_token
from app.domain.enums import ProcessType
from app.domain.events import EventIn
from app.domain.steps import STEPS
from app.main import create_app
from app.persistence.db import transaction
from app.persistence.models import Job, Membership, RejectedEntry, Session, User
from app.reports import labels
from app.reports.build import stamp
from app.services import collector, jobs, processing
from tests.integration.conftest import Client, Feed, Login, Seed, drain
from tests.integration.test_observation_limits import Script, deadlines, pages, reply
from tests.integration.test_reliability import client, push, request

__all__ = ["client", "pages"]


async def member(feed: Feed, username: str, role: str) -> None:
    async with transaction() as session:
        user_id = await session.scalar(select(User.id).where(User.username == username))
        session.add(
            Membership(workspace_id=feed.workspace_id, user_id=user_id, role=role, is_active=True, version=1)
        )


async def test_lost_membership_ends_access_with_the_next_request(
    quick: str, feed: Feed, login: Login
) -> None:
    await member(feed, "support", "IT_SUPPORT")
    user = await login("support", feed.key)
    assert (await user.get("/incidents")).status_code == 200
    async with transaction() as session:
        await session.execute(
            update(Membership).where(Membership.workspace_id == feed.workspace_id).values(is_active=False)
        )
    assert (await user.get("/incidents")).status_code == 401


async def test_session_ends_after_its_lifetime(quick: str, login: Login) -> None:
    user = await login("support")
    mine = Session.token_hash == hash_token(user.cookies[get_settings().cookie_name])
    async with transaction() as session:
        row = await session.scalar(select(Session).where(mine))
        assert row
        left = row.expires_at - datetime.now(UTC)
        assert timedelta(hours=7, minutes=55) < left <= timedelta(hours=8)
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert (await user.get("/auth/me")).status_code == 401


async def test_outdated_version_changes_neither_a_user_nor_a_link(seed_quick: Seed, login: Login) -> None:
    admin = await login("admin", await seed_quick())
    person = next(u for u in (await admin.ok("/users"))["items"] if u["username"] == "audit")
    body = {"role": "IT_SUPPORT", "is_active": True, "expected_version": person["version"] + 1}
    refused = [await admin.command("PATCH", f"/users/{person['id']}", body)]
    loose = (await admin.ok("/observations/unlinked"))["items"][0]
    refused.append(
        await admin.command(
            "POST",
            f"/observations/{loose['id']}/link",
            {
                "process_id": "PROC-2026-00482",
                "reason": "Bezug telefonisch geklärt",
                "expected_version": loose["version"] + 1,
            },
        )
    )
    for response in refused:
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "VERSION_CONFLICT"
    assert person in (await admin.ok("/users"))["items"]
    assert loose in (await admin.ok("/observations/unlinked"))["items"]


async def test_only_the_owner_of_a_lease_can_extend_or_fail_it(client: httpx.AsyncClient, feed: Feed) -> None:
    await push(client, feed, request(feed))
    async with transaction() as session:
        [job] = await jobs.claim(session, jobs.PROCESS_EVENT, "owner", 1)
    with pytest.raises(jobs.LeaseLost):
        async with transaction() as session:
            await jobs.extend(session, job.id, "stranger")
    async with transaction() as session:
        await jobs.fail(session, job.id, "stranger", "ERROR")
    async with transaction() as session:
        kept = await session.get_one(Job, job.id)
        assert (kept.status, kept.lease_owner, kept.last_error) == ("LEASED", "owner", None)
        await jobs.extend(session, job.id, "owner")


async def test_every_cell_of_the_export_equals_the_list(quick: str, login: Login) -> None:
    user = await login("support")
    report = (await user.command("POST", "/reports", {"format": "csv", "filters": {}})).json()
    raw = (await user.get(f"/reports/{report['id']}/download")).content.decode("utf-8-sig")
    exported = {r[0]: r for r in csv.reader(io.StringIO(raw), delimiter=";") if r and r[0][:4] == "INC-"}

    def instant(value: str | None) -> str:
        return stamp(datetime.fromisoformat(value)) if value else ""

    listed = (await user.ok("/incidents", page_size=100))["items"]
    assert len(listed) == len(exported) > 0
    for item in listed:
        row = exported[item["incident_key"]]
        assert row[1] == labels.INCIDENT_STATUS[item["status"]]
        assert row[2] == labels.PRIORITY[item["priority"]]
        assert row[4] == item["title"]
        assert row[5] == (item["process_id"] or "")
        assert row[8:11] == [item["owner_team"], str(item["occurrence_count"]), instant(item["opened_at"])]
        assert row[12] == instant(item["recovered_at"])


async def test_unreadable_entry_is_checked_in_the_interface(
    quick: str, feed: Feed, pages: Script, login: Login
) -> None:
    await member(feed, "support", "IT_SUPPORT")
    await member(feed, "audit", "AUDITOR")
    pages(
        Page(
            [
                RawItem(1, request(feed, at="11:30")),
                RawItem(2, reply(feed) | {"business_outcome": "CONFIRMED_V2"}),
            ]
        )
    )
    await collector.collect(feed.source_id)
    await drain()
    support, audit = await login("support", feed.key), await login("audit", feed.key)
    shown = await audit.ok("/interfaces")
    assert shown["rejected_total"] == 1
    [entry] = shown["rejected"]
    assert entry["error"] == "business_outcome: enum"
    path, body = f"/rejected/{entry['id']}/acknowledge", {"reason": "Im Quellsystem geprüft"}
    assert (await audit.command("POST", path, body)).status_code == 403
    assert (await support.command("POST", path, {"reason": "ok"})).status_code == 422
    assert await deadlines(feed) == {"EV-1": "OBSERVATION_GAP"}
    assert (await support.command("POST", path, body)).status_code == 200
    again = await support.command("POST", path, body)
    assert again.json()["error"]["code"] == "ALREADY_ACKNOWLEDGED"
    await drain()
    assert (await support.ok("/interfaces"))["rejected_total"] == 0
    assert await deadlines(feed) == {"EV-1": "BREACHED"}
    assert "source.rejected_acknowledged" in {e["action"] for e in (await audit.ok("/audit"))["items"]}
    async with transaction() as session:
        assert await session.scalar(
            select(RejectedEntry.id).where(RejectedEntry.id == uuid.UUID(entry["id"]))
        )


async def test_process_names_the_outage_that_hides_its_state(quick: str, login: Login) -> None:
    support, business = await login("support"), await login("fachbereich")
    hit: dict[str, Any] = await support.ok("/processes/PROC-2026-00106")
    assert hit["process"]["business_status"] == "UNKNOWN"
    assert hit["incidents"] == []
    [outage] = hit["source_incidents"]
    assert (outage["process_id"], outage["owner_team"]) == (None, "IT-Betrieb")
    assert (await support.ok("/processes/PROC-2026-00482"))["source_incidents"] == []
    seen = await business.get("/processes/PROC-2026-00106")
    if seen.status_code == 200:  # the incident of another team stays hidden
        assert seen.json()["source_incidents"] == []


async def test_status_change_is_refused_in_german(quick: str, login: Login) -> None:
    support: Client = await login("support")
    item = (await support.ok("/incidents", status="OPEN"))["items"][0]
    for target, text in (("OPEN", "hat diesen Status bereits"), ("CLOSED", None)):
        response = await support.command(
            "POST",
            f"/incidents/{item['id']}/transition",
            {"target": target, "expected_version": item["version"], "reason": "Nur ein Versuch"},
        )
        assert response.status_code in {403, 409, 422}
        message = response.json()["error"]["message_de"]
        assert not any(code in message for code in labels.INCIDENT_STATUS), message
        assert text is None or text in message


def test_openapi_examples_are_valid() -> None:
    schemas = create_app().openapi()["components"]["schemas"]
    [example] = schemas["EventIn"]["examples"]
    event = EventIn.model_validate(example)
    assert event.step in STEPS
    assert event.process_type in set(ProcessType)
    assert set(schemas["ErrorOut"]["examples"][0]["error"]) == set(schemas["ErrorDetail"]["properties"])


@pytest.mark.parametrize(("demo", "code"), [("false", 0), ("true", 1)])
def test_setup_asks_for_a_demo_password_only_in_demo_mode(tmp_path: Path, demo: str, code: int) -> None:
    source = Path(__file__).resolve().parents[3] / "scripts" / "init_demo.py"
    (tmp_path / "scripts").mkdir()
    script = tmp_path / "scripts" / "init_demo.py"
    script.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    present = f"DEMO_MODE={demo}\nPOSTGRES_PASSWORD=a\nSOURCE_TOKEN_PEPPER=b\nSIMULATOR_TOKEN=c\n"
    (tmp_path / ".env").write_text(present, encoding="utf-8")
    result = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=False)
    assert result.returncode == code, result.stdout
    assert (tmp_path / ".env").read_text(encoding="utf-8") == present


async def test_acknowledging_does_not_block_the_worker_and_vice_versa(
    feed: Feed, login: Login, pages: Script
) -> None:
    await member(feed, "support", "IT_SUPPORT")
    pages(Page([RawItem(1, request(feed, at="11:30")), RawItem(2, {"event_id": "EV-R"})]))
    await collector.collect(feed.source_id)
    await drain()
    support = await login("support", feed.key)
    [entry] = (await support.ok("/interfaces"))["rejected"]
    path = f"/rejected/{entry['id']}/acknowledge"
    async with transaction() as session:  # what a worker does with a batch that opens an incident
        workspace = await processing.lock_workspace(session, feed.workspace_id)
        workspace.incident_seq += 1
        await session.flush()
        command = asyncio.create_task(support.command("POST", path, {"reason": "Im Quellsystem geprüft"}))
        await asyncio.sleep(0.4)
        await jobs.enqueue(session, feed.workspace_id, jobs.EVALUATE, {}, dedupe_key="evaluate")
    assert (await command).status_code == 200
