"""Every figure equals the list behind it, for the same filter, person and moment."""

import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text, update

from app.persistence.db import transaction
from app.persistence.models import Incident, Workspace
from app.services import queries
from app.services.queries import Filters, Scope
from tests.integration.conftest import Feed, Login, Seed, drain
from tests.integration.test_reliability import client, push
from tests.integration.test_reports import content_of, create

__all__ = ["client"]
ACTIVE = ("OPEN", "ACKNOWLEDGED", "IN_PROGRESS")


async def figures(feed: Feed, **filters: str) -> dict[str, Any]:
    async with transaction() as session:
        return await queries.figures(session, Filters.model_validate(filters), Scope(feed.workspace_id))


@pytest.mark.parametrize(
    "filters",
    [
        {},
        {"team": "IT-Betrieb"},
        {"team": "Marktkommunikation"},
        {"code": "COLLECT_UNAUTHORIZED"},
        {"code": "MISSING_MALO_ID"},
        {"priority": "KRITISCH"},
        {"interface": "IF-MSB-MW-02"},
        {"partner": "NB-001"},
        {"sender": "LF"},
        {"process_type": "Messwertübermittlung"},
        {"from": "2026-01-15T07:00:00Z", "to": "2026-01-15T09:00:00Z"},
    ],
)
async def test_figures_and_lists_agree(quick: str, login: Login, filters: dict[str, str]) -> None:
    for name in ("support", "fachbereich"):
        user = await login(name)
        shown = (await user.ok("/overview", **filters))["figures"]
        active = await user.ok("/incidents", **filters, status="ACTIVE")
        assert shown["active_incidents"] == active["total"], (name, filters)
        overdue = await user.ok("/deadlines", **filters, status="OVERDUE")
        assert shown["overdue_waits"] == overdue["total"], (name, filters)
        unknown = await user.ok("/processes", **filters, status="UNKNOWN")
        assert shown["processes"]["UNKNOWN"] == unknown["total"], (name, filters)
        for status in ("failed", "completed"):
            messages = await user.ok("/messages", **filters, status=status.upper())
            assert shown["technical_failure"][status] == messages["total"], (name, filters, status)
        violated = await user.ok("/deadlines", **filters, status="VIOLATED")
        assert shown["violated_deadlines"] == violated["total"], (name, filters)


async def test_processes_of_a_source_outage_are_counted(quick: str, login: Login) -> None:
    support = await login("support")
    for filters in ({"team": "IT-Betrieb"}, {"code": "COLLECT_UNAUTHORIZED"}, {"priority": "KRITISCH"}):
        shown = (await support.ok("/overview", **filters))["figures"]
        assert shown["processes"]["UNKNOWN"] == 1, filters
    listed = await support.ok("/processes", team="IT-Betrieb", status="UNKNOWN")
    assert listed["total"] == 1


async def test_closed_incident_is_no_open_interval(seed_quick: Seed, login: Login) -> None:
    admin = await login("admin", await seed_quick())
    for item in (await admin.ok("/incidents", status="ACTIVE", page_size=100))["items"]:
        closed = await admin.command(
            "POST",
            f"/incidents/{item['id']}/transition",
            {
                "target": "CLOSED",
                "expected_version": item["version"],
                "reason": "Das war ein Fehlalarm.",
                "resolution_kind": "FALSE_ALARM",
            },
        )
        assert closed.status_code == 200, closed.text
    shown = (await admin.ok("/overview"))["figures"]
    assert shown["active_incidents"] == 0
    assert shown["time_to_assign"]["open_intervals"] == 0
    assert shown["time_to_resolve"]["open_intervals"] == 0


async def test_repeated_delivery_without_a_message_id_is_counted(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    event = feed.event(
        "E1", "MESSWERT_EXPECTED", "11:55", process_id="P-1", process_type="Messwertübermittlung"
    )
    for _ in range(4):
        await push(client, feed, event)
    await drain()
    assert (await figures(feed))["redeliveries"] == 3
    assert (await figures(feed, **{"from": "2026-01-15T11:56:00Z"}))["redeliveries"] == 0


async def test_series_shows_that_a_feed_has_stopped(client: httpx.AsyncClient, feed: Feed) -> None:
    event = feed.event("E1", "MALO_IDENT_REQUEST", "06:00", process_id="P-1", message_id="M-1")
    await push(client, feed, event)
    await drain()
    now = datetime(2026, 1, 15, 12, tzinfo=UTC)
    async with transaction() as session:
        shown = await queries.message_series(
            session, Filters.model_validate({"from": "2026-01-15T04:00:00Z"}), Scope(feed.workspace_id), now
        )
    assert shown["points"][0]["at"].hour == 4
    assert shown["points"][-1]["at"].hour >= 11
    assert sum(point["messages"] for point in shown["points"]) == 1


@pytest.mark.parametrize("kind", ["csv", "xlsx", "pdf"])
async def test_report_without_any_source_is_still_created(quick: str, login: Login, kind: str) -> None:
    business = await login("fachbereich")
    _, raw = await create(business, kind, code="CERTIFICATE_EXPIRED")
    assert "Nur Team Marktkommunikation" in content_of(kind, raw)


async def test_report_names_its_scope(quick: str, login: Login) -> None:
    report, raw = await create(await login("support"), "csv")
    assert report["team_scope"] is None
    assert "Gesamter Arbeitsbereich" in content_of("csv", raw)
    limited, _ = await create(await login("fachbereich"), "csv")
    assert limited["team_scope"] == "Marktkommunikation"


async def test_reports_are_listed_newest_first(seed_quick: Seed, login: Login) -> None:
    support = await login("support", await seed_quick())
    created = [(await create(support, "csv"))[0]["report_id"] for _ in range(5)]
    listed = [item["report_id"] for item in (await support.ok("/reports"))["items"]]
    assert listed == created[::-1]


async def test_report_shows_one_moment(
    seed_quick: Seed, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = await seed_quick()
    support = await login("support", key)
    real = queries.figures

    async def with_change(session: Any, filters: Filters, scope: Scope) -> dict[str, Any]:
        async with transaction() as other:
            await other.execute(
                update(Incident).where(Incident.workspace_id == scope.workspace_id).values(status="CLOSED")
            )
        return await real(session, filters, scope)

    monkeypatch.setattr(queries, "figures", with_change)
    report, _ = await create(support, "csv", status="ACTIVE")
    assert report["summary"]["incidents"] == report["summary"]["active_incidents"] > 0


@pytest.mark.parametrize(
    "filters",
    [
        {"q": "a\x01b"},
        {"from": "0001-01-01T00:00:00+14:00"},
        {"from": "9999-12-31T23:59:59-10:00"},
        {"to": "1900-01-01T00:00:00Z"},
    ],
)
async def test_filter_that_cannot_be_used_is_refused(
    quick: str, login: Login, filters: dict[str, str]
) -> None:
    support = await login("support")
    for path in ("/overview", "/incidents"):
        assert (await support.get(path, params=filters)).status_code == 422, path
    for kind in ("csv", "pdf", "xlsx"):
        report = await support.command("POST", "/reports", {"format": kind, "filters": filters})
        assert report.status_code == 422, kind


async def test_long_period_has_a_limited_number_of_points(quick: str, login: Login) -> None:
    support = await login("support")
    shown = await support.ok("/overview", **{"from": "2001-01-01T00:00:00Z"})
    assert 0 < len(shown["series"]["points"]) <= 500


async def test_audit_rows_cannot_be_changed(quick: str) -> None:
    for statement in (
        "UPDATE audit_events SET action = 'x'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ):
        with pytest.raises(Exception, match="audit"):
            async with transaction() as session:
                await session.execute(text(statement))
    async with transaction() as session:
        workspace = await session.scalar(select(Workspace.id).where(Workspace.key == quick))
    assert isinstance(workspace, uuid.UUID)
