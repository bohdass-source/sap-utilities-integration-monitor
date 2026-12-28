"""Linking, episodes and deadlines must not depend on the order in which the facts arrive."""

import random
from datetime import UTC, datetime
from itertools import permutations
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.domain import linking
from app.domain.enums import IncidentStatus, Role
from app.persistence.db import transaction
from app.persistence.models import (
    AuditEvent,
    Deadline,
    IncidentEvent,
    Interface,
    Link,
    Notification,
    Observation,
    Partner,
    Process,
    Source,
    Workspace,
)
from app.services import incidents, processing, sources
from app.services.audit import SYSTEM
from tests.integration.conftest import Feed, Login, drain, incidents_of, new_feed, process_of
from tests.integration.test_reliability import client, count, push

__all__ = ["client"]
SWITCH, METER = "Lieferantenwechsel", "Messwertübermittlung"


def at(hour: int, minute: int) -> datetime:
    return datetime(2026, 1, 15, hour, minute, tzinfo=UTC)


async def clock(feed: Feed, now: datetime) -> None:
    async with transaction() as session:
        (await session.get_one(Workspace, feed.workspace_id)).demo_now = now


async def send(client: httpx.AsyncClient, feed: Feed, *events: dict[str, Any]) -> None:
    for event in events:
        assert (await push(client, feed, event)).status_code == 202
    await drain()


async def link_states(feed: Feed) -> dict[str, str]:
    async with transaction() as session:
        rows = await session.scalars(select(Observation).where(Observation.workspace_id == feed.workspace_id))
        return {row.event_id: row.link_state for row in rows}


async def audit_of(feed: Feed, action: str) -> list[AuditEvent]:
    async with transaction() as session:
        rows = await session.scalars(
            select(AuditEvent).where(
                AuditEvent.workspace_id == feed.workspace_id, AuditEvent.action == action
            )
        )
        return list(rows)


async def link(feed: Feed, event_id: str, process_key: str) -> None:
    async with transaction() as session:
        workspace = await processing.lock_workspace(session, feed.workspace_id)
        observation = await session.scalar(
            select(Observation).where(
                Observation.workspace_id == feed.workspace_id, Observation.event_id == event_id
            )
        )
        process = await session.scalar(
            select(Process).where(
                Process.workspace_id == feed.workspace_id, Process.process_key == process_key
            )
        )
        assert observation
        assert process
        await processing.link_manually(
            session, workspace, observation, process, reason="Gleiche Akte im System", actor=SYSTEM
        )
    await drain()


async def close_first(feed: Feed, now: datetime, last: IncidentStatus = IncidentStatus.CLOSED) -> None:
    stored = (await incidents_of(feed.workspace_id))[0]
    async with transaction() as session:
        incident = await incidents.lock_for_update(session, feed.workspace_id, stored.id, stored.version)
        for target in (IncidentStatus.ACKNOWLEDGED, IncidentStatus.RESOLVED, IncidentStatus.CLOSED):
            await incidents.transition(
                session,
                incident,
                target=target,
                role=Role.ADMIN,
                actor=SYSTEM,
                now=now,
                reason="Die Ursache ist nachweislich behoben.",
            )
            if target is last:
                break


def switch_case(feed: Feed, key: str, minute: int) -> list[dict[str, Any]]:
    """One supplier switch that waits for its confirmation. All cases share one correlation id."""
    case = {"process_id": key, "process_type": SWITCH, "correlation_id": "SHARED"}
    ident, begin = {**case, "operation_id": f"{key}-ID"}, {**case, "operation_id": f"{key}-LB"}
    known = {"business_outcome": "IDENTIFIED", "malo_id_present": True}
    return [
        feed.event(f"{key}-1", "MALO_IDENT_REQUEST", f"09:{minute:02}", **ident),
        feed.event(f"{key}-2", "MALO_IDENT_RESPONSE", f"09:{minute + 2:02}", **ident, **known),
        feed.event(f"{key}-3", "LIEFERBEGINN_SUBMIT", f"09:{minute + 4:02}", malo_id_present=True, **begin),
    ]


@pytest.mark.parametrize("reply_position", [1, 2])
async def test_shared_correlation_id_never_decides_by_order(
    client: httpx.AsyncClient, reply_position: int
) -> None:
    feed = await new_feed(at(9, 13))
    confirmation = feed.event(
        "R", "LIEFERBEGINN_CONFIRM", "09:12", business_outcome="ACCEPTED", correlation_id="SHARED"
    )
    batches = [switch_case(feed, "P-A", 2), switch_case(feed, "P-B", 1)]
    batches.insert(reply_position, [confirmation])
    for batch in batches:
        await send(client, feed, *batch)
    assert (await link_states(feed))["R"] == "AMBIGUOUS"
    for key in ("P-A", "P-B"):
        assert (await process_of(feed.workspace_id, key)).business_status == "WAITING_FOR_REPLY"
    assert len(await audit_of(feed, "observation.link_withdrawn")) == (1 if reply_position == 1 else 0)


async def test_correlation_id_of_other_partners_is_not_trusted(client: httpx.AsyncClient, feed: Feed) -> None:
    await clock(feed, at(9, 13))
    ours = {"sender_partner_id": "LF-001", "receiver_partner_id": "NB-001"}
    await send(client, feed, *[event | ours for event in switch_case(feed, "P-A", 2)])
    foreign = {"sender_partner_id": "NB-009", "receiver_partner_id": "LF-015"}
    confirmation = feed.event(
        "R", "LIEFERBEGINN_CONFIRM", "09:12", business_outcome="ACCEPTED", correlation_id="SHARED", **foreign
    )
    await send(client, feed, confirmation)
    assert (await link_states(feed))["R"] == "AMBIGUOUS"
    assert (await process_of(feed.workspace_id, "P-A")).business_status == "WAITING_FOR_REPLY"


async def test_manual_link_brings_waiting_replies_along(client: httpx.AsyncClient, feed: Feed) -> None:
    request, response, submit = switch_case(feed, "P-A", 2)
    begin = {"operation_id": "OP-LB", "correlation_id": "C-LB", "message_id": "M-1"}
    unlinked = {k: v for k, v in submit.items() if k not in ("process_id", "process_type")} | begin
    confirmation = feed.event("R", "LIEFERBEGINN_CONFIRM", "09:12", business_outcome="ACCEPTED", **begin)
    await send(client, feed, request, response, unlinked, confirmation)
    assert (await link_states(feed))["R"] == "PENDING"
    await link(feed, submit["event_id"], "P-A")
    assert (await link_states(feed))["R"] == "LINKED"
    assert (await process_of(feed.workspace_id, "P-A")).business_status == "COMPLETED"
    assert await incidents_of(feed.workspace_id) == []


async def test_breach_of_a_wait_that_never_existed_is_withdrawn(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    """The repeated request was seen first. The original one and its reply prove another history."""
    case = {"process_id": "P-1", "process_type": "MaLo-ID-Ermittlung", "operation_id": "OP-1"}
    await send(client, feed, feed.event("E-1", "MALO_IDENT_REQUEST", "11:30", **case))
    assert len(await incidents_of(feed.workspace_id)) == 1
    known = {"business_outcome": "IDENTIFIED", "malo_id_present": True}
    await send(
        client,
        feed,
        feed.event("E-0", "MALO_IDENT_REQUEST", "11:28", **case),
        feed.event("R", "MALO_IDENT_RESPONSE", "11:40", **case, **known),
    )
    async with transaction() as session:
        rows = await session.scalars(select(Deadline).where(Deadline.workspace_id == feed.workspace_id))
        assert [d.start_event_id for d in rows if d.breached_at] == []
    [incident] = await incidents_of(feed.workspace_id)
    assert incident.recovered_at
    assert len(await audit_of(feed, "deadline.breach_revised")) == 1


def meter_values(feed: Feed, event_id: str, when: str, code: str | None = None) -> dict[str, Any]:
    failed = code is not None
    return feed.event(
        event_id,
        "MESSWERT_PROCESSED",
        when,
        process_id="P-1",
        process_type=METER,
        operation_id="M",
        business_outcome="PROCESSING_ERROR" if failed else "PROCESSED",
        technical_status="FAILED" if failed else "COMPLETED",
        error_code=code,
    ) | ({"technical_status": "FAILED"} if failed else {})


async def test_failure_after_the_recovery_opens_an_episode_even_if_reported_late(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    await clock(feed, at(9, 52))
    code = "METER_PLAUSIBILITY_FAILED"
    case = {"process_id": "P-1", "process_type": METER, "operation_id": "M"}
    expected = feed.event("M-E", "MESSWERT_EXPECTED", "08:55", **case)
    results = meter_values(feed, "M-1", "09:00", code), meter_values(feed, "M-2", "09:50")
    await send(client, feed, expected, *results)
    await clock(feed, at(10, 0))
    await close_first(feed, at(10, 0))
    await clock(feed, at(10, 5))
    await send(client, feed, meter_values(feed, "M-0", "08:59", code))
    assert len(await incidents_of(feed.workspace_id)) == 1
    await send(client, feed, meter_values(feed, "M-3", "09:55", code))
    first, second = await incidents_of(feed.workspace_id)
    assert (first.status, second.status, second.episode_no) == ("CLOSED", "OPEN", 2)


async def test_reply_before_its_request_moves_the_incident_instead_of_doubling_it(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    request, response, submit = switch_case(feed, "P-A", 40)
    await clock(feed, at(9, 58))
    rejection = feed.event(
        "R", "LIEFERBEGINN_CONFIRM", "09:46", process_id="P-A", business_outcome="REJECTED"
    )
    await send(client, feed, request, response, rejection)
    [early] = await incidents_of(feed.workspace_id)
    await send(client, feed, submit)
    [incident] = await incidents_of(feed.workspace_id)
    assert (incident.id, incident.operation_id) == (early.id, submit["operation_id"])
    assert incident.recovered_at is None
    assert await count(Notification, feed.workspace_id) == 1
    async with transaction() as session:
        kinds = await session.scalars(
            select(IncidentEvent.kind).where(IncidentEvent.incident_id == incident.id)
        )
        assert "OPERATION_ASSIGNED" in set(kinds)


async def test_interfaces_and_partners_of_a_push_source_can_be_filtered(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    case = {"process_id": "P-1", "process_type": "MaLo-ID-Ermittlung", "operation_id": "OP-1"}
    there = {"sender_role": "LF", "receiver_role": "NB"}
    there |= {"sender_partner_id": "LF-9", "receiver_partner_id": "NB-9"}
    back = {"sender_role": "NB", "receiver_role": "LF"}
    back |= {"sender_partner_id": "NB-9", "receiver_partner_id": "LF-9"}
    known = {"business_outcome": "IDENTIFIED", "malo_id_present": True}
    reply = feed.event(
        "E-2", "MALO_IDENT_RESPONSE", "11:52", interface_id="IF-9", message_id="M-2", **case, **known, **back
    )
    await send(client, feed, reply)
    async with transaction() as session:
        interface = await session.scalar(select(Interface).where(Interface.workspace_id == feed.workspace_id))
        assert interface
        assert (interface.sender_role, interface.receiver_role) == (None, None)
    request = feed.event(
        "E-1", "MALO_IDENT_REQUEST", "11:50", interface_id="IF-9", message_id="M-1", **case, **there
    )
    await send(client, feed, request)
    async with transaction() as session:
        interface = await session.scalar(select(Interface).where(Interface.workspace_id == feed.workspace_id))
        assert interface
        assert (interface.interface_key, interface.name) == ("IF-9", "IF-9")
        assert (interface.sender_role, interface.receiver_role) == ("LF", "NB")
        partners = await session.execute(
            select(Partner.partner_key, Partner.role).where(Partner.workspace_id == feed.workspace_id)
        )
        assert dict(partners.tuples().all()) == {"LF-9": "LF", "NB-9": "NB"}


async def test_real_logs_never_share_a_workspace_with_the_simulation(
    seed_quick: Any, monkeypatch: pytest.MonkeyPatch, login: Login
) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "cpi_live_enabled", True)
    key = await seed_quick()
    with pytest.raises(RuntimeError, match="workspace of their own"):
        await sources.create_source(key, "cpi-01", "CPI", "SAP_CLOUD_INTEGRATION", "cloud_integration")
    async with transaction() as session:
        statement = (
            select(Source.id).join(Workspace).where(Workspace.key == key, Source.source_key == "cpi-01")
        )
        assert await session.scalar(statement) is None


LF, NB, MSB = "LF-001", "NB-001", "MSB-001"


def between(sender: str, receiver: str) -> dict[str, str]:
    return {"sender_partner_id": sender, "receiver_partner_id": receiver}


@pytest.mark.parametrize("proof", ["operation", "partners"])
async def test_every_order_of_arrival_leads_to_the_same_links(client: httpx.AsyncClient, proof: str) -> None:
    """Two processes share a correlation id. Either the operation or the partners tell whose reply it is."""
    outcomes = set()
    for order in permutations(range(4)):
        feed = await new_feed(at(9, 13))
        request, response, submit = switch_case(feed, "P-A", 2)
        reply: dict[str, Any] = {"business_outcome": "ACCEPTED", "correlation_id": "SHARED"}
        other = switch_case(feed, "P-B", 1)
        if proof == "operation":
            reply["operation_id"] = submit["operation_id"]
        else:
            # The identification runs with another partner, so the grid operator is new to the process.
            request, response = request | between(LF, MSB), response | between(MSB, LF)
            submit |= between(LF, NB)
            reply |= between(NB, LF)
            other = [event | between("LF-015", "NB-009") for event in other]
        batches = [
            [request, response],
            [submit],
            [feed.event("R", "LIEFERBEGINN_CONFIRM", "09:12", **reply)],
            other,
        ]
        for position in order:
            await send(client, feed, *batches[position])
        ours, theirs = [await process_of(feed.workspace_id, key) for key in ("P-A", "P-B")]
        outcomes.add(((await link_states(feed))["R"], ours.business_status, theirs.business_status))
        assert await incidents_of(feed.workspace_id) == [], order
    assert outcomes == {("LINKED", "COMPLETED", "WAITING_FOR_REPLY")}


async def test_manual_link_of_a_foreign_message_does_not_harm_a_finished_process(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    await clock(feed, at(9, 40))
    reply = {"business_outcome": "ACCEPTED", "correlation_id": "SHARED"}
    ours = [event | between(LF, NB) for event in switch_case(feed, "P-A", 2)]
    confirmation = feed.event("OK", "LIEFERBEGINN_CONFIRM", "09:12", **reply, **between(NB, LF))
    foreign = feed.event("R", "LIEFERBEGINN_CONFIRM", "09:13", **reply, **between("NB-009", "LF-015"))
    theirs = [
        e | between("LF-015", "NB-009") | {"correlation_id": "OWN"} for e in switch_case(feed, "P-Z", 3)
    ]
    await send(client, feed, *ours, confirmation, *theirs, foreign)
    assert (await link_states(feed))["R"] == "AMBIGUOUS"
    await link(feed, "R", "P-Z")
    assert (await link_states(feed))["OK"] == "LINKED"
    for key in ("P-A", "P-Z"):
        assert (await process_of(feed.workspace_id, key)).business_status == "COMPLETED"


async def test_late_request_does_not_report_a_decided_refusal_again(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    request, response, submit = switch_case(feed, "P-A", 40)
    await clock(feed, at(9, 58))
    rejection = feed.event(
        "R", "LIEFERBEGINN_CONFIRM", "09:46", process_id="P-A", business_outcome="REJECTED"
    )
    await send(client, feed, request, response, rejection)
    await close_first(feed, at(9, 58), IncidentStatus.RESOLVED)
    await send(client, feed, submit)
    [incident] = await incidents_of(feed.workspace_id)
    assert (incident.status, incident.operation_id) == ("RESOLVED", submit["operation_id"])
    assert await count(Notification, feed.workspace_id) == 1


MASTER = "Stammdatenänderung"


def submit(feed: Feed, event_id: str, when: str, key: str, operation: str, **changes: Any) -> dict[str, Any]:
    case = {
        "process_id": key,
        "process_type": MASTER,
        "operation_id": operation,
        "message_id": f"M-{event_id}",
    }
    return feed.event(event_id, "STAMMDATEN_SUBMIT", when, **(case | changes))


def confirm(
    feed: Feed, event_id: str, when: str, outcome: str = "ACCEPTED", **changes: Any
) -> dict[str, Any]:
    case = {"message_id": f"M-{event_id}", "business_outcome": outcome}
    return feed.event(event_id, "STAMMDATEN_CONFIRM", when, **(case | changes))


async def refusals(feed: Feed) -> list[tuple[str | None, bool, list[str]]]:
    found = [i for i in await incidents_of(feed.workspace_id) if i.rule_code == "MASTER_DATA_REJECTED"]
    return sorted((i.operation_id, i.recovered_at is not None, i.occurrence_ids) for i in found)


async def test_open_refusal_is_not_hidden_by_the_recovery_of_another_operation(
    client: httpx.AsyncClient,
) -> None:
    for order in ([0, 1, 2, 3, 4, 5], [0, 1, 3, 2, 4, 5]):
        feed = await new_feed(at(9, 24))
        events = [
            submit(feed, "A", "09:00", "P-1", "OP1"),
            confirm(feed, "RA", "09:05", "REJECTED", process_id="P-1", operation_id="OP1"),
            submit(feed, "B", "09:10", "P-1", "OP2"),
            confirm(feed, "RB", "09:12", "REJECTED", process_id="P-1"),
            submit(feed, "A2", "09:20", "P-1", "OP1"),
            confirm(feed, "RA2", "09:22", process_id="P-1", operation_id="OP1"),
        ]
        for position in order:
            await send(client, feed, events[position])
        assert await refusals(feed) == [("OP1", True, ["RA"]), ("OP2", False, ["RB"])], order


async def test_reply_with_an_operation_of_its_own_is_never_split(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    ident = {"process_type": "MaLo-ID-Ermittlung", "correlation_id": "C"}
    reply = {"operation_id": "NB-7", "correlation_id": "C", "message_id": "M-R"}
    first = feed.event("R1", "MALO_IDENT_RESPONSE", "11:51", technical_status="PROCESSING", **reply)
    second = feed.event("R2", "MALO_IDENT_RESPONSE", "11:52", business_outcome="IDENTIFIED", **reply)
    await send(client, feed, feed.event("A", "MALO_IDENT_REQUEST", "11:50", process_id="P-A", **ident))
    await send(client, feed, first, second)
    assert (await process_of(feed.workspace_id, "P-A")).business_status == "COMPLETED"
    for number in (1, 2):
        await send(
            client, feed, feed.event(f"B{number}", "MALO_IDENT_REQUEST", "11:50", process_id="P-B", **ident)
        )
        states = await link_states(feed)
        assert (states["R1"], states["R2"]) == ("AMBIGUOUS", "AMBIGUOUS")
    assert (await process_of(feed.workspace_id, "P-A")).business_status == "WAITING_FOR_REPLY"


async def test_partners_of_a_manual_link_do_not_contradict_the_right_reply(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    await clock(feed, at(9, 40))
    reply = confirm(feed, "R", "09:05", correlation_id="C", **between(NB, LF))
    foreign = confirm(feed, "H", "09:06", correlation_id="E", **between("ZZ-1", "YY-1"))
    await send(client, feed, submit(feed, "A", "09:00", "P-1", "OP1", correlation_id="C"), reply, foreign)
    await link(feed, "H", "P-1")
    assert (await link_states(feed))["R"] == "LINKED"
    assert (await process_of(feed.workspace_id, "P-1")).business_status == "COMPLETED"


async def test_partner_named_under_another_correlation_id_explains_the_reply(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    await clock(feed, at(9, 40))
    request, response, begin = switch_case(feed, "P-A", 2)
    reply = feed.event(
        "R",
        "LIEFERBEGINN_CONFIRM",
        "09:12",
        business_outcome="ACCEPTED",
        correlation_id="SHARED",
        **between(NB, LF),
    )
    await send(client, feed, request | between(LF, MSB), response | between(MSB, LF), reply)
    assert (await link_states(feed))["R"] == "AMBIGUOUS"
    await send(client, feed, begin | between(LF, NB) | {"correlation_id": "C-LB"})
    assert (await link_states(feed))["R"] == "LINKED"
    assert (await process_of(feed.workspace_id, "P-A")).business_status == "COMPLETED"
    assert await incidents_of(feed.workspace_id) == []


def random_messages(rng: random.Random) -> list[dict[str, Any]]:
    """Two processes that share ids, replies with any reference and sometimes one that a person assigns."""
    partners = {"P-A": (LF, NB), "P-B": ("LF-015", "NB-009")}
    found: list[dict[str, Any]] = []
    for key, pair in partners.items():
        for number in range(rng.randint(1, 2)):
            own = rng.choice([f"{key}-O", f"{key}-O{number}", "SHARED-OP"])
            case = {"process_id": key, "process_type": MASTER, "operation_id": own}
            named = between(*pair) if rng.random() < 0.6 else {}
            found.append({"event_id": f"{key}{number}", "step": "STAMMDATEN_SUBMIT", **case, **named})
    for number in range(rng.randint(1, 3)):
        operation = rng.choice([None, None, "P-A-O", "P-B-O", "SHARED-OP", "NB-7", "NB-7"])
        sender, receiver = rng.choice(list(partners.values()))
        named = between(receiver, sender) if rng.random() < 0.6 else {}
        found.append(
            {"event_id": f"R{number}", "step": "STAMMDATEN_CONFIRM", "operation_id": operation, **named}
        )
    if rng.random() < 0.5:
        hand = {"operation_id": rng.choice([None, "H-1"]), **between("ZZ-1", "YY-1")}
        found.append({"event_id": "HAND", "step": "STAMMDATEN_CONFIRM", **hand})
    for event, minute in zip(found, rng.sample(range(1, 40), len(found)), strict=True):
        event |= {"at": f"09:{minute:02}", "correlation_id": rng.choice(["C", "C", "D"])}
        event["message_id"] = f"M-{event['event_id']}"
        if event["step"] == "STAMMDATEN_CONFIRM":
            event["business_outcome"] = rng.choice(["ACCEPTED", "REJECTED"])
        if event["event_id"] == "HAND":
            event["correlation_id"] = "E"
    return found


async def assert_links_follow_from_all_facts(feed: Feed) -> None:
    """The service reads only what a new message may concern. The rules over everything must agree with it."""
    async with transaction() as session:
        stored = (
            await session.execute(
                select(Observation, Link)
                .outerjoin(Link, Link.observation_id == Observation.id)
                .where(Observation.workspace_id == feed.workspace_id)
            )
        ).all()
    facts, rest = linking.Facts(), {}
    for o, stored_link in stored:
        by_hand = stored_link is not None and stored_link.method == "MANUAL"
        if o.process_id and (by_hand or stored_link is None):
            facts.add(o.process_id, o.source_id, o.operation_id, o.correlation_id, by_hand=by_hand)
            if not by_hand:
                facts.partners[o.process_id] |= {
                    p for p in (o.sender_partner_key, o.receiver_partner_key) if p
                }
        elif not o.process_ref:
            rest[o.id] = (o, stored_link)
    messages = [
        linking.Unassigned(
            o.id,
            o.source_id,
            o.operation_id,
            o.correlation_id,
            frozenset(p for p in (o.sender_partner_key, o.receiver_partner_key) if p),
        )
        for o, _ in rest.values()
    ]
    for message_id, decision in linking.decide(facts, messages).items():
        o, stored_link = rest[message_id]
        method = stored_link.method if stored_link else None
        expected = (decision.state, decision.process_id, decision.method, decision.reason)
        assert (o.link_state, o.process_id, method, o.link_reason) == expected, o.event_id


async def outcome(feed: Feed) -> tuple[Any, ...]:
    async with transaction() as session:
        rows = await session.scalars(select(Process).where(Process.workspace_id == feed.workspace_id))
        processes = {row.id: row for row in rows}
        seen = await session.scalars(select(Observation).where(Observation.workspace_id == feed.workspace_id))
        links = {
            o.event_id: processes[o.process_id].process_key if o.process_id else o.link_state for o in seen
        }
        stored = await session.scalars(select(Deadline).where(Deadline.workspace_id == feed.workspace_id))
        waits = {(d.operation_id, d.start_event_id, d.state, d.reply_event_id) for d in stored}
    states = {p.process_key: p.business_status for p in processes.values()}
    active = {
        (processes[i.process_id].process_key, i.operation_id, i.rule_code)
        for i in await incidents_of(feed.workspace_id)
        if i.process_id and i.recovered_at is None
    }
    return links, states, {wait for wait in waits if wait[2] != "CANCELLED"}, active


@pytest.mark.parametrize("seed", range(12))
async def test_random_messages_lead_to_the_same_result_in_every_order(
    client: httpx.AsyncClient, seed: int
) -> None:
    rng = random.Random(seed)
    messages = random_messages(rng)
    expected = None
    for _ in range(3):
        feed = await new_feed(at(9, 45))
        waiting = "HAND" in {m["event_id"] for m in messages}
        rest = list(messages)
        while rest:
            size = rng.randint(1, 3)
            batch, rest = rest[:size], rest[size:]
            await send(client, feed, *[feed.event(**message) for message in batch])
            await assert_links_follow_from_all_facts(feed)
            states = await link_states(feed)
            if waiting and "HAND" in states and "P-A" in {k[:3] for k in states}:
                await link(feed, "HAND", "P-A")
                await assert_links_follow_from_all_facts(feed)
                waiting = False
        result = await outcome(feed)
        expected = expected or result
        assert result == expected, [m["event_id"] for m in messages]
        rng.shuffle(messages)


async def test_partner_named_under_another_operation_withdraws_a_foreign_reply(
    client: httpx.AsyncClient,
) -> None:
    """Both processes use the same operation id, and only one of them has named its partners at first."""
    for order in ([0, 1, 2, 3, 4], [0, 1, 3, 4, 2]):
        feed = await new_feed(at(9, 10))
        events = [
            submit(feed, "A1", "09:00", "P-A", "SHARED", **between(LF, NB)),
            submit(feed, "B1", "09:01", "P-B", "SHARED"),
            confirm(feed, "R", "09:03", operation_id="SHARED", **between("NB-009", "LF-009")),
            submit(feed, "B2", "09:02", "P-B", "OTHER", **between("LF-015", "NB-015")),
            confirm(feed, "RB2", "09:04", operation_id="OTHER", **between("NB-015", "LF-015")),
        ]
        for position in order:
            await send(client, feed, events[position])
        assert (await link_states(feed))["R"] == "AMBIGUOUS", order
        assert (await process_of(feed.workspace_id, "P-B")).business_status == "WAITING_FOR_REPLY"


async def test_incident_follows_its_only_refusal_to_another_operation(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    await clock(feed, at(9, 7))
    first = submit(feed, "A", "09:00", "P-1", "OP1")
    await send(client, feed, first, confirm(feed, "RA", "09:05", "REJECTED", operation_id="OP1"))
    await close_first(feed, at(9, 7), IncidentStatus.RESOLVED)
    await clock(feed, at(9, 30))
    second = confirm(feed, "RB", "09:25", "REJECTED", process_id="P-1")
    await send(client, feed, submit(feed, "A2", "09:20", "P-1", "OP1"), second)
    assert await refusals(feed) == [("OP1", False, ["RA"]), ("OP1", False, ["RB"])]
    # Now two requests were open when the refusal came, so nobody knows which one it means.
    await send(client, feed, submit(feed, "B", "09:21", "P-1", "OP2"))
    assert await refusals(feed) == [("-", False, ["RB"]), ("OP1", False, ["RA"])]
    assert await count(Notification, feed.workspace_id) == 2
