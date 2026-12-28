"""An export shows exactly what the list shows, for the same filter and the same person."""

import csv
import hashlib
import io
from typing import Any

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from tests.integration.conftest import Feed, Login, Seed, drain


async def create(client: Any, kind: str, **filters: str) -> tuple[dict[str, Any], bytes]:
    created = await client.command("POST", "/reports", {"format": kind, "filters": filters})
    assert created.status_code == 201, created.text
    report = created.json()
    download = await client.get(f"/reports/{report['id']}/download")
    assert download.status_code == 200
    assert "attachment" in download.headers["content-disposition"]
    assert "simulation" in report["filename"]
    assert hashlib.sha256(download.content).hexdigest() == report["sha256"]
    return report, download.content


def content_of(kind: str, raw: bytes) -> str:
    if kind == "csv":
        return raw.decode("utf-8-sig")
    if kind == "xlsx":
        book = load_workbook(io.BytesIO(raw))
        return "\n".join(
            str(value)
            for sheet in book
            for row in sheet.iter_rows(values_only=True)
            for value in row
            if value is not None
        )
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(raw)).pages)


@pytest.mark.parametrize("kind", ["csv", "xlsx", "pdf"])
async def test_report_equals_list(quick: str, login: Login, kind: str) -> None:
    client = await login("support")
    filters = {"team": "Marktkommunikation", "status": "ACTIVE"}
    listed = await client.ok("/incidents", page_size=100, **filters)
    report, raw = await create(client, kind, **filters)
    assert report["summary"]["incidents"] == listed["total"]
    text = content_of(kind, raw)
    assert "Simulation" in text
    every = (await client.ok("/incidents", page_size=100))["items"]
    wanted = {i["incident_key"] for i in listed["items"]}
    for incident in every:
        assert (incident["incident_key"] in text) == (incident["incident_key"] in wanted)


async def test_csv_has_one_row_per_incident(quick: str, login: Login) -> None:
    client = await login("support")
    listed = await client.ok("/incidents", page_size=100)
    _, raw = await create(client, "csv")
    rows = [r for r in csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";") if r]
    keys = [r[0] for r in rows if r[0].startswith("INC-")]
    assert sorted(keys) == sorted(i["incident_key"] for i in listed["items"])


async def test_team_report_stays_inside_the_team(quick: str, login: Login) -> None:
    business = await login("fachbereich")
    support = await login("support")
    report, raw = await create(business, "csv")
    text = content_of("csv", raw)
    every = (await support.ok("/incidents", page_size=100))["items"]
    for incident in every:
        mine = incident["owner_team"] == "Marktkommunikation"
        assert (incident["incident_key"] in text) == mine
    full, _ = await create(support, "csv")
    assert (await business.get(f"/reports/{full['id']}/download")).status_code == 404
    assert (await support.get(f"/reports/{report['id']}")).status_code == 200


async def test_auditor_reads_but_does_not_create(quick: str, login: Login) -> None:
    report, _ = await create(await login("support"), "csv")
    auditor = await login("audit")
    denied = await auditor.command("POST", "/reports", {"format": "csv", "filters": {}})
    assert denied.status_code == 403
    assert (await auditor.get(f"/reports/{report['id']}/download")).status_code == 200


async def test_invalid_filter_is_refused(quick: str, login: Login) -> None:
    client = await login("support")
    response = await client.command("POST", "/reports", {"format": "csv", "filters": {"url": "http://x"}})
    assert response.status_code == 422


async def test_old_report_does_not_change(seed_quick: Seed, login: Login) -> None:
    workspace = await seed_quick()
    support, admin = await login("support", workspace), await login("admin", workspace)
    report, before = await create(support, "csv")
    assert (
        await admin.command("POST", "/demo/scenarios/MAIN/advance", {"expected_step": 1})
    ).status_code == 200
    await drain()
    assert (await support.get(f"/reports/{report['id']}/download")).content == before


async def test_figures_equal_the_lists_behind_them(quick: str, login: Login) -> None:
    client = await login("support")
    for extra in ({}, {"team": "IT-Betrieb"}, {"process_type": "Lieferantenwechsel"}):
        figures = (await client.ok("/overview", **extra))["figures"]
        active = await client.ok("/incidents", status="ACTIVE", **extra)
        critical = await client.ok("/incidents", status="ACTIVE", priority="KRITISCH", **extra)
        assert figures["active_incidents"] == active["total"]
        assert figures["critical_incidents"] == critical["total"]


async def test_no_data_is_not_a_percentage(quick: str, login: Login, feed: Feed) -> None:
    client = await login("support")
    empty = {"from": "2030-01-01T00:00:00Z", "to": "2030-01-02T00:00:00Z"}
    figures = (await client.ok("/overview", **empty))["figures"]
    technical = figures["technical_failure"]
    assert (technical["failed"], technical["completed"], technical["rate"]) == (0, 0, None)
    assert figures["time_to_assign"]["median_seconds"] is None
    _, raw = await create(client, "csv", **empty)
    assert "Keine Daten" in raw.decode("utf-8-sig")
