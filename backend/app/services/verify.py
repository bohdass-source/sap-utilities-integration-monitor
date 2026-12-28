"""Compare the database with the independent expectation file of a profile."""

import json
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.domain.enums import DeadlineState, LinkState
from app.persistence.models import (
    Deadline,
    InboxEvent,
    Incident,
    IncidentAffected,
    Interface,
    Message,
    Notification,
    Observation,
    Partner,
    Process,
    Quarantine,
    Source,
)

IncidentRow = tuple[str, str, int, str, bool, int, str, int, str]


async def snapshot(session: AsyncSession, workspace_id: uuid.UUID) -> dict[str, Any]:
    async def count(model: Any, *where: Any) -> int:
        statement = select(func.count()).select_from(model).where(model.workspace_id == workspace_id, *where)
        return await session.scalar(statement) or 0

    async def waits(*where: Any) -> list[str]:
        statement = select(Process.process_key).join(Deadline, Deadline.process_id == Process.id).distinct()
        return sorted(await session.scalars(statement.where(Process.workspace_id == workspace_id, *where)))

    affected = (
        select(func.count())
        .select_from(IncidentAffected)
        .where(IncidentAffected.incident_id == Incident.id)
        .correlate(Incident)
        .scalar_subquery()
    )
    incident_rows = await session.execute(
        select(Incident, Process.process_key, Source.source_key, affected)
        .join(Source, Source.id == Incident.source_id)
        .outerjoin(Process, Process.id == Incident.process_id)
        .where(Incident.workspace_id == workspace_id)
    )
    return {
        "totals": {
            "messages": await count(Message),
            "processes": await count(Process),
            "interfaces": await count(Interface),
            "suppliers": await count(Partner, Partner.role == "LF"),
            "grid_operators": await count(Partner, Partner.role == "NB"),
        },
        "processes": {
            key: status
            for key, status in await session.execute(
                select(Process.process_key, Process.business_status).where(
                    Process.workspace_id == workspace_id
                )
            )
        },
        "message_statuses": {
            status: number
            for status, number in await session.execute(
                select(Message.technical_status, func.count())
                .where(Message.workspace_id == workspace_id)
                .group_by(Message.technical_status)
                .order_by(Message.technical_status)
            )
        },
        "overdue_replies": await waits(Deadline.state == DeadlineState.BREACHED),
        "violated_deadlines": await waits(Deadline.breached_at.is_not(None)),
        "incidents": sorted(
            (
                process_key or source_key,
                incident.rule_code,
                incident.episode_no,
                incident.status,
                incident.recovered_at is not None,
                incident.occurrence_count,
                incident.priority,
                affected_count,
                incident.owner_team,
            )
            for incident, process_key, source_key, affected_count in incident_rows
        ),
        "unassigned": sorted(
            await session.scalars(
                select(Observation.event_id).where(
                    Observation.workspace_id == workspace_id, Observation.link_state != LinkState.LINKED
                )
            )
        ),
        "quarantined": sorted(
            await session.scalars(select(Quarantine.event_id).where(Quarantine.workspace_id == workspace_id))
        ),
        "redelivered": sorted(
            await session.scalars(
                select(InboxEvent.event_id).where(
                    InboxEvent.workspace_id == workspace_id, InboxEvent.redelivery_count > 0
                )
            )
        ),
        "primary_notifications": await count(Notification, Notification.kind == "PRIMARY"),
    }


def load_expected(profile: str) -> dict[str, Any]:
    path = get_settings().fixtures_dir / profile / "expected.json"
    content: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return content


def compare(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    differences: list[str] = []
    for key, value in actual["totals"].items():
        if expected["totals"][key] != value:
            differences.append(f"totals.{key}: expected {expected['totals'][key]}, got {value}")
    for process, status in expected["processes"].items():
        got = actual["processes"].get(process)
        if got != status:
            differences.append(f"process {process}: expected {status}, got {got}")
    for process in actual["processes"].keys() - expected["processes"].keys():
        differences.append(f"process {process}: not expected")
    wanted: list[IncidentRow] = sorted(
        (
            i["process_id"] or i["source_id"],
            i["code"],
            i["episode"],
            i["status"],
            i["recovered"],
            i["occurrences"],
            i["priority"],
            i["affected"],
            i["owner_team"],
        )
        for i in expected["incidents"]
    )
    got_rows = actual["incidents"]
    differences += [f"incident missing: {row}" for row in wanted if row not in got_rows]
    differences += [f"incident not expected: {row}" for row in got_rows if row not in wanted]
    if len(wanted) != len(got_rows):
        differences.append(f"incident count: expected {len(wanted)}, got {len(got_rows)}")
    lists = ("unassigned", "quarantined", "redelivered", "overdue_replies", "violated_deadlines")
    for key in (*lists, "message_statuses"):
        if expected[key] != actual[key]:
            differences.append(f"{key}: expected {expected[key]}, got {actual[key]}")
    if actual["primary_notifications"] != len(wanted):
        differences.append(
            f"primary notifications: expected {len(wanted)}, got {actual['primary_notifications']}"
        )
    return differences
