"""Idempotent demo setup. A repeated run adds nothing, removes nothing and keeps user decisions."""

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.demo import fetch_manifest, simulator_client
from app.core.clock import system_now
from app.core.config import get_settings
from app.core.security import hash_password, verify_password
from app.domain.enums import (
    ACTIVE_INCIDENT_STATUSES,
    CollectionState,
    IncidentStatus,
    ResolutionKind,
    Role,
    Team,
)
from app.persistence.db import get_engine, transaction
from app.persistence.models import (
    Incident,
    Interface,
    Membership,
    Partner,
    PolicyVersion,
    Process,
    Source,
    User,
    Workspace,
)
from app.services import incidents, jobs
from app.services.audit import DEMO_DIRECTOR
from app.services.knowledge import load_archive, load_runbooks

Drain = Callable[[uuid.UUID], Awaitable[None]]

DEMO_USERS = (
    ("admin", "Alex Admin (Demo)", Role.ADMIN, None),
    ("beratung", "Kim Beratung (Demo)", Role.SAP_CONSULTANT, None),
    ("support", "Robin Support (Demo)", Role.IT_SUPPORT, Team.IT_SUPPORT),
    ("fachbereich", "Sascha Fachbereich (Demo)", Role.FACHBEREICH, Team.MARKTKOMMUNIKATION),
    ("audit", "Toni Audit (Demo)", Role.AUDITOR, None),
)
NAMES = {
    "quick": "Küstenstrom Demo",
    "full": "Küstenstrom Demo (Volldaten)",
    "isolated": "Nordlicht Demo",
    "live": "Küstenstrom Demo (Live-Simulation)",
}


async def seed(profile: str, seed_value: int, workspace_key: str, drain: Drain) -> str:
    """Two runs for the same workspace follow each other. The second one then finds everything done."""
    async with get_engine().connect() as connection:
        lock = await connection.execution_options(isolation_level="AUTOCOMMIT")
        key = func.hashtextextended(f"seed:{workspace_key}", 0)
        await lock.execute(select(func.pg_advisory_lock(key)))
        try:
            return await _seed(profile, seed_value, workspace_key, drain)
        finally:
            await lock.execute(select(func.pg_advisory_unlock(key)))


async def _seed(profile: str, seed_value: int, workspace_key: str, drain: Drain) -> str:
    settings = get_settings()
    if not settings.demo_mode:
        raise RuntimeError("demo seeding is disabled outside demo mode")
    async with simulator_client() as client:
        manifest = await fetch_manifest(client, profile, seed_value)

    async with transaction() as session:
        workspace = await _workspace(session, profile, seed_value, workspace_key, manifest)
        await _reference_data(session, workspace.id, manifest)
        await _users(session, workspace)
        await load_runbooks(session)
        await load_archive(session, workspace.id)
        repeated = workspace.seeded_at is not None
        reached = workspace.demo_now
        if profile == "live":
            # The adapter delivers what happens after this time, so it is needed before the first read.
            workspace.seeded_at = workspace.seeded_at or system_now()

    if repeated or profile == "live":
        await _collect(workspace.id, None)
        await drain(workspace.id)
        return "ALREADY_SEEDED" if repeated else "SEEDED"

    for phase in manifest["phases"]:
        as_of = datetime.fromisoformat(phase["as_of"])
        if reached and as_of < reached:
            continue  # an interrupted run got further; its decisions must not be taken a second time
        await _collect(workspace.id, as_of)
        await drain(workspace.id)
        await _apply_actions(workspace.id, phase["actions"])
        await drain(workspace.id)
    async with transaction() as session:
        (await session.get_one(Workspace, workspace.id)).seeded_at = system_now()
    return "SEEDED"


async def _workspace(
    session: AsyncSession, profile: str, seed_value: int, key: str, manifest: dict[str, Any]
) -> Workspace:
    workspace = await session.scalar(select(Workspace).where(Workspace.key == key))
    if workspace is not None:
        if workspace.profile != profile or workspace.seed != seed_value:
            raise RuntimeError(f"workspace '{key}' already belongs to another profile or seed")
        return workspace
    live = profile == "live"
    workspace = Workspace(
        id=uuid.uuid4(),
        key=key,
        name=NAMES[profile] if key == profile else f"{NAMES[profile]} [{key}]",
        clock_mode="system" if live else "demo",
        demo_now=None if live else datetime.fromisoformat(manifest["phases"][0]["as_of"]),
        profile=profile,
        seed=seed_value,
        demo_releases=[],
    )
    session.add(workspace)
    await session.flush()
    return workspace


async def _reference_data(session: AsyncSession, workspace_id: uuid.UUID, manifest: dict[str, Any]) -> None:
    def rows(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{"id": uuid.uuid4(), "workspace_id": workspace_id, **item} for item in items]

    await session.execute(
        insert(Source)
        .values(
            rows(
                [
                    {
                        "source_key": s["source_id"],
                        "name": s["name"],
                        "system_kind": s["system_kind"],
                        "adapter": "demo",
                        "collection_state": CollectionState.ACTIVE,
                        "stale_after_seconds": 3600,
                    }
                    for s in manifest["sources"]
                ]
            )
        )
        .on_conflict_do_nothing()
    )
    source_ids = {
        key: value
        for key, value in await session.execute(
            select(Source.source_key, Source.id).where(Source.workspace_id == workspace_id)
        )
    }
    await session.execute(
        insert(Interface)
        .values(
            rows(
                [
                    {
                        "interface_key": i["interface_id"],
                        "name": i["name"],
                        "source_id": source_ids[i["source_id"]],
                        "sender_role": i["sender_role"],
                        "receiver_role": i["receiver_role"],
                    }
                    for i in manifest["interfaces"]
                ]
            )
        )
        .on_conflict_do_nothing()
    )
    await session.execute(
        insert(Partner)
        .values(
            rows(
                [
                    {"partner_key": p["partner_id"], "name": p["name"], "role": p["role"]}
                    for p in manifest["partners"]
                ]
            )
        )
        .on_conflict_do_nothing()
    )
    await session.execute(
        insert(PolicyVersion)
        .values(
            rows(
                [
                    {
                        "version": 1,
                        "warn_after_seconds": 600,
                        "breach_after_seconds": 900,
                        "escalate_after_seconds": 3600,
                        "valid_from": datetime(2020, 1, 1, tzinfo=UTC),
                        "note": "Interne Demonstrationsregel ohne Bezug zu gesetzlichen Fristen",
                    }
                ]
            )
        )
        .on_conflict_do_nothing()
    )


async def _users(session: AsyncSession, workspace: Workspace) -> None:
    password = get_settings().demo_user_password.get_secret_value()
    if len(password) < 12:
        raise RuntimeError("DEMO_USER_PASSWORD is missing or too short; run scripts/init_demo.py first")
    prefix = "nord-" if workspace.profile == "isolated" else ""
    for username, display_name, role, team in DEMO_USERS:
        name = f"{prefix}{username}"
        user = await session.scalar(select(User).where(User.username == name))
        if user is None:
            user = User(
                id=uuid.uuid4(),
                username=name,
                display_name=display_name,
                password_hash=hash_password(password),
            )
            session.add(user)
            await session.flush()
        elif user.display_name == display_name and not verify_password(user.password_hash, password):
            # The password in .env was changed. An account of a real person has another display name.
            user.password_hash = hash_password(password)
        await session.execute(
            insert(Membership)
            .values(
                id=uuid.uuid4(),
                workspace_id=workspace.id,
                user_id=user.id,
                role=role,
                team=team,
                version=1,
            )
            .on_conflict_do_nothing()
        )


async def _collect(workspace_id: uuid.UUID, as_of: datetime | None) -> None:
    async with transaction() as session:
        workspace = await session.get_one(Workspace, workspace_id)
        if as_of is not None and workspace.demo_now is not None:
            workspace.demo_now = max(workspace.demo_now, as_of)
        # A repeated seed leaves known outages alone instead of adding failed attempts.
        readable: ColumnElement[bool] = Source.last_error_code.is_(None)
        if as_of is not None:
            readable = or_(readable, Source.last_attempt_at < as_of)
        for source in await session.scalars(
            select(Source).where(Source.workspace_id == workspace_id, Source.adapter == "demo", readable)
        ):
            await jobs.enqueue_collect(session, source)
        await jobs.enqueue(session, workspace_id, jobs.EVALUATE, {}, dedupe_key="evaluate")


async def _apply_actions(workspace_id: uuid.UUID, actions: list[dict[str, Any]]) -> None:
    """Scripted operator decisions of the scenario, clearly labelled as simulation in the audit log."""
    async with transaction() as session:
        assignee = await session.scalar(select(User.id).where(User.username == "support"))
        for action in actions:
            incident = await session.scalar(
                select(Incident)
                .join(Process, Process.id == Incident.process_id)
                .where(
                    Incident.workspace_id == workspace_id,
                    Process.process_key == action["process_id"],
                    Incident.rule_code == action["code"],
                    Incident.status.in_(ACTIVE_INCIDENT_STATUSES),
                )
                .with_for_update(of=Incident)
            )
            if incident is None or incident.status != IncidentStatus.OPEN:
                continue
            await _handle(session, incident, action, assignee)


async def _handle(
    session: AsyncSession, incident: Incident, action: dict[str, Any], assignee: uuid.UUID | None
) -> None:
    assigned_at = datetime.fromisoformat(action["assigned_at"])
    resolved_at = datetime.fromisoformat(action["resolved_at"])
    target = IncidentStatus(action["target"])
    await incidents.assign(
        session,
        incident,
        team=Team(incident.owner_team),
        assignee_id=assignee,
        actor=DEMO_DIRECTOR,
        now=assigned_at,
    )
    path = [
        (IncidentStatus.ACKNOWLEDGED, assigned_at),
        (IncidentStatus.IN_PROGRESS, assigned_at),
        (IncidentStatus.RESOLVED, resolved_at),
        (IncidentStatus.CLOSED, resolved_at),
    ]
    for status, at in path:
        await incidents.transition(
            session,
            incident,
            target=status,
            role=Role.ADMIN,
            actor=DEMO_DIRECTOR,
            now=at,
            reason=action["reason"] if status in (IncidentStatus.RESOLVED, IncidentStatus.CLOSED) else None,
            kind=ResolutionKind(action["kind"]) if action["kind"] else None,
        )
        if status is target:
            break
