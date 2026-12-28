"""Main story and S01 to S12 through collector, inbox, worker and API."""

from typing import Any

from sqlalchemy import func, select

from app.persistence.db import transaction
from app.persistence.models import Workspace
from app.services import verify
from tests.integration.conftest import Login, Seed, drain

MAIN = "PROC-2026-00482"


async def incidents(client: Any, process: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = (await client.ok(f"/processes/{process}"))["incidents"]
    return items


async def test_quick_profile_matches_the_independent_manifest(quick: str) -> None:
    async with transaction() as session:
        workspace_id = await session.scalar(select(Workspace.id).where(Workspace.key == quick))
        assert workspace_id
        actual = await verify.snapshot(session, workspace_id)
    assert verify.compare(verify.load_expected("quick"), actual) == []


async def test_main_story(quick: str, login: Login) -> None:
    client = await login("support")
    detail = await client.ok(f"/processes/{MAIN}")
    assert detail["process"]["technical_status"] == "FAILED"
    assert detail["process"]["business_status"] == "BLOCKED"
    assert detail["last_http_status"] == 422
    assert detail["last_error"] == "Missing Marktlokations-ID"
    assert detail["monitor_send_count"] == 0
    [incident] = detail["incidents"]
    assert incident["occurrence_count"] == 4
    assert incident["source_retry_count"] == 3
    assert incident["owner_team"] == "Marktkommunikation"

    case = await client.ok(f"/incidents/{incident['incident_key']}")
    assert case["evidence_ids"] == ["EV-0482-03", "EV-0482-04", "EV-0482-07"]
    assert case["finding_de"] == "Die MaLo-ID lag in der Antwort vor, fehlt aber in der Folgeanfrage."
    timeline = (await client.ok(f"/processes/{MAIN}/timeline"))["items"]
    assert [item["event_id"] for item in timeline] == [f"EV-0482-0{n}" for n in range(1, 8)]
    assert [item["attempt_no"] for item in timeline[3:]] == [1, 2, 3, 4]


async def test_s01_healthy_identification(quick: str, login: Login) -> None:
    detail = await (await login("support")).ok("/processes/PROC-2026-00101")
    assert detail["process"]["business_status"] == "COMPLETED"
    assert detail["incidents"] == []


async def test_s02_transport_success_is_no_answer(quick: str, login: Login) -> None:
    detail = await (await login("support")).ok("/processes/PROC-2026-00102")
    assert detail["process"]["technical_status"] == "COMPLETED"
    assert detail["process"]["business_status"] == "WAITING_FOR_REPLY"
    [incident] = detail["incidents"]
    assert incident["rule_code"] == "REPLY_MISSING_IDENT"


async def test_s02_breach_opens_exactly_one_incident(seed_quick: Seed, login: Login) -> None:
    client = await login("admin", await seed_quick())
    process = "PROC-2026-00122"
    before = await client.ok(f"/processes/{process}")
    assert [d["state"] for d in before["deadlines"]] == ["WARNING"]
    assert before["incidents"] == []
    response = await client.command("POST", "/demo/scenarios/S02W/advance", {"expected_step": 1})
    assert response.status_code == 200, response.text
    await drain()
    await drain()
    after = await client.ok(f"/processes/{process}")
    assert [d["state"] for d in after["deadlines"]] == ["BREACHED"]
    assert [i["rule_code"] for i in after["incidents"]] == ["REPLY_MISSING_IDENT"]


async def test_s03_identical_event_has_one_effect(quick: str, login: Login) -> None:
    client = await login("support")
    items = (await client.ok("/processes/PROC-2026-00103/timeline"))["items"]
    assert len(items) == 2
    assert [item["redelivery_count"] for item in items] == [0, 1]
    assert await incidents(client, "PROC-2026-00103") == []


async def test_s04_other_content_goes_to_quarantine(quick: str, login: Login) -> None:
    client = await login("beratung")
    [entry] = await client.ok("/quarantine")
    assert entry["event_id"] == "EV-00104-02"
    assert {d["field"] for d in entry["differences"]} == {"business_outcome", "malo_id_present"}
    items = (await client.ok("/processes/PROC-2026-00104/timeline"))["items"]
    assert items[-1]["business_outcome"] == "IDENTIFIED"
    assert [i["rule_code"] for i in await incidents(client, "PROC-2026-00104")] == ["EVENT_CONFLICT"]


async def test_s05_reading_recovers_after_two_failures(quick: str, login: Login) -> None:
    client = await login("support")
    interfaces = (await client.ok("/interfaces"))["items"]
    [interface] = [i for i in interfaces if i["interface_id"] == "IF-CPI-SD-01"]
    attempts = (await client.ok(f"/interfaces/{interface['id']}"))["attempts"]
    run = [a for a in attempts if a["run_id"] == attempts[0]["run_id"]]
    assert sorted((a["attempt_no"], a["http_status"]) for a in run) == [(1, 503), (2, 503), (3, 200)]
    assert interface["freshness"] == "FRESH"
    detail = await client.ok("/processes/PROC-2026-00105")
    assert detail["process"]["business_status"] == "COMPLETED"
    assert detail["process"]["source_retry_count"] == 0


async def test_s06_unauthorized_reading_pauses_the_source(quick: str, login: Login) -> None:
    client = await login("support")
    detail = await client.ok("/processes/PROC-2026-00106")
    assert detail["process"]["business_status"] == "UNKNOWN"
    [item] = (await client.ok("/incidents", code="COLLECT_UNAUTHORIZED"))["items"]
    assert (item["priority"], item["owner_team"]) == ("KRITISCH", "IT-Betrieb")
    case = await client.ok(f"/incidents/{item['incident_key']}")
    assert [a["key"] for a in case["affected"]] == ["PROC-2026-00106"]
    notifications = (await client.ok("/notifications"))["items"]
    assert [n["recipient_team"] for n in notifications if n["incident_key"] == item["incident_key"]] == [
        "IT-Betrieb"
    ]
    [interface] = [i for i in (await client.ok("/interfaces"))["items"] if i["source"] == "sim-msb-02"]
    assert interface["freshness"] == "PAUSED"


async def test_s07_meter_processing_failure(quick: str, login: Login) -> None:
    client = await login("support")
    [incident] = await incidents(client, "PROC-2026-00107")
    assert incident["category"] == "Messwertverarbeitung"
    assert incident["interface"] == "IF-ERP-MW-01"
    last = (await client.ok("/processes/PROC-2026-00107/timeline"))["items"][-1]
    assert last["message_id"]


async def test_s08_late_reply_keeps_the_breach_and_shows_recovery(quick: str, login: Login) -> None:
    client = await login("support")
    detail = await client.ok("/processes/PROC-2026-00108")
    assert detail["process"]["business_status"] == "COMPLETED"
    [deadline] = detail["deadlines"]
    assert deadline["state"] == "MET_LATE"
    assert deadline["breached_at"] < deadline["resolved_at"]
    [incident] = detail["incidents"]
    assert incident["recovered_at"] == deadline["resolved_at"]


async def test_s09_rejection_over_working_transport(quick: str, login: Login) -> None:
    client = await login("support")
    detail = await client.ok("/processes/PROC-2026-00109")
    assert detail["process"]["technical_status"] == "COMPLETED"
    assert detail["process"]["business_status"] == "REJECTED"
    case = await client.ok(f"/incidents/{detail['incidents'][0]['incident_key']}")
    assert case["retry_text_de"].startswith("Nein")


async def test_s10_reply_before_request(quick: str, login: Login) -> None:
    client = await login("support")
    detail = await client.ok("/processes/PROC-2026-00110")
    assert detail["process"]["business_status"] == "COMPLETED"
    page = await client.ok("/processes", q="PROC-2026-00110")
    assert page["total"] == 1


async def test_s11_ambiguous_reply_is_linked_by_a_person(seed_quick: Seed, login: Login) -> None:
    client = await login("beratung", await seed_quick())
    [item] = (await client.ok("/observations/unlinked"))["items"]
    assert (item["event_id"], item["link_state"]) == ("EV-S11-01", "AMBIGUOUS")
    body = {
        "process_id": "PROC-2026-00111",
        "reason": "Absprache mit dem Netzbetreiber",
        "expected_version": item["version"],
    }
    linked = await client.command("POST", f"/observations/{item['id']}/link", body)
    assert linked.status_code == 200, linked.text
    await drain()
    assert (await client.ok("/observations/unlinked"))["total"] == 0
    assert (await client.ok("/processes/PROC-2026-00111"))["process"]["business_status"] == "COMPLETED"
    untouched = await client.ok("/processes/PROC-2026-00131")
    assert untouched["process"]["business_status"] == "WAITING_FOR_REPLY"
    audit = (await client.ok("/audit", q="PROC-2026-00111"))["items"]
    assert any("link" in entry["action"] for entry in audit)
    again = await client.command("POST", f"/observations/{item['id']}/link", body)
    assert again.status_code == 409


async def test_s12_new_episode_but_not_for_an_old_copy(quick: str, login: Login) -> None:
    client = await login("support")
    episodes = sorted(await incidents(client, "PROC-2026-00112"), key=lambda i: i["incident_key"])
    assert [e["status"] for e in episodes] == ["CLOSED", "OPEN"]
    case = await client.ok(f"/incidents/{episodes[1]['incident_key']}")
    assert [e["key"] for e in case["episodes"]] == [episodes[0]["incident_key"]]


async def test_recovery_needs_the_business_confirmation(seed_quick: Seed, login: Login) -> None:
    workspace = await seed_quick()
    admin = await login("admin", workspace)
    support = await login("support", workspace)
    consultant = await login("beratung", workspace)
    key = (await incidents(support, MAIN))[0]["incident_key"]

    async def move(client: Any, target: str, **extra: Any) -> Any:
        version = (await client.ok(f"/incidents/{key}"))["incident"]["version"]
        return await client.command(
            "POST",
            f"/incidents/{key}/transition",
            {"target": target, "expected_version": version, **extra},
        )

    for target in ("ACKNOWLEDGED", "IN_PROGRESS"):
        assert (await move(support, target)).status_code == 200
    assert (await move(support, "RESOLVED")).status_code == 422
    assert (
        await admin.command("POST", "/demo/scenarios/MAIN/advance", {"expected_step": 1})
    ).status_code == 200
    await drain()
    detail = await support.ok(f"/processes/{MAIN}")
    assert detail["process"]["technical_status"] == "COMPLETED"
    assert detail["process"]["business_status"] == "WAITING_FOR_REPLY"
    case = await support.ok(f"/incidents/{key}")
    assert case["correction_event_id"] == "EV-0482-08"
    assert case["incident"]["recovered_at"] is None

    reason = "Mapping ergänzt und den Eingang geprüft."
    assert (await move(support, "RESOLVED", reason=reason)).status_code == 200
    refused = await move(consultant, "CLOSED", reason=reason, resolution_kind="FIXED")
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "RECOVERY_NOT_OBSERVED"

    assert (
        await admin.command("POST", "/demo/scenarios/MAIN/advance", {"expected_step": 2})
    ).status_code == 200
    await drain()
    assert (await support.ok(f"/processes/{MAIN}"))["process"]["business_status"] == "COMPLETED"
    assert (await move(support, "CLOSED", reason=reason)).status_code == 403
    assert (await move(consultant, "CLOSED", reason=reason, resolution_kind="FIXED")).status_code == 200
    closed = await support.ok(f"/incidents/{key}")
    assert closed["recovery_event_id"] == "EV-0482-09"
    assert [i["status"] for i in await incidents(support, MAIN)] == ["CLOSED"]


async def test_seeding_twice_changes_nothing(quick: str) -> None:
    from app.persistence.models import AuditEvent, FetchAttempt, InboxEvent, Incident, Notification
    from app.services import seeding
    from simulator.model import SEED

    async def counts() -> list[int | None]:
        async with transaction() as session:
            workspace = select(Workspace.id).where(Workspace.key == quick).scalar_subquery()
            return [
                await session.scalar(
                    select(func.count()).select_from(model).where(model.workspace_id == workspace)
                )
                for model in (InboxEvent, Incident, Notification, AuditEvent)
            ]

    assert FetchAttempt.__tablename__
    before = await counts()
    assert await seeding.seed("quick", SEED, quick, drain) == "ALREADY_SEEDED"
    assert await counts() == before
