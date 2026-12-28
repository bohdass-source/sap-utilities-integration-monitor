import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.commands import IdempotencyHeader, run_once
from app.api.db import DbSession
from app.api.schemas import (
    AuditItem,
    AuditPage,
    CommandOut,
    PolicyIn,
    PolicyList,
    PolicyOut,
    UserIn,
    UserList,
    UserOut,
    UserPatch,
)
from app.auth.principal import CurrentPrincipal, Principal, allow, allow_change
from app.core.clock import workspace_now
from app.core.security import hash_password
from app.domain.enums import Role
from app.domain.errors import Conflict, NotFound, Unprocessable
from app.persistence.models import AuditEvent, Membership, PolicyVersion, Session, User, Workspace
from app.services import audit
from app.services.processing import lock_workspace
from app.services.queries import ListQuery

router = APIRouter(tags=["Verwaltung"])
AdminChange = Annotated[Principal, Depends(allow_change(Role.ADMIN))]


@router.get("/audit")
async def list_audit(
    f: ListQuery,
    session: DbSession,
    principal: Annotated[
        Principal, Depends(allow(Role.ADMIN, Role.SAP_CONSULTANT, Role.IT_SUPPORT, Role.AUDITOR))
    ],
) -> AuditPage:
    workspace = await session.get_one(Workspace, principal.workspace_id)
    where = [AuditEvent.workspace_id == workspace.id]
    if f.from_:
        where.append(AuditEvent.at >= f.from_)
    if f.to:
        where.append(AuditEvent.at < f.to)
    if f.q:
        query = f.q.upper()
        where.append(
            or_(
                func.upper(AuditEvent.object_id) == query,
                AuditEvent.trace_id == f.q,
                func.upper(AuditEvent.actor_label).contains(query, autoescape=True),
            )
        )
    if f.code:
        where.append(AuditEvent.action == f.code)
    total = await session.scalar(select(func.count()).select_from(AuditEvent).where(*where)) or 0
    rows = await session.scalars(
        select(AuditEvent)
        .where(*where)
        .order_by(AuditEvent.at.desc(), AuditEvent.id.desc())
        .limit(f.page_size)
        .offset((f.page - 1) * f.page_size)
    )
    return AuditPage(
        items=[
            AuditItem(
                id=a.id,
                at=a.at,
                recorded_at=a.recorded_at,
                actor=a.actor_label,
                actor_type=a.actor_type,
                action=a.action,
                object_type=a.object_type,
                object_id=a.object_id,
                trace_id=a.trace_id,
                diff=a.diff,
            )
            for a in rows
        ],
        total=total,
        page=f.page,
        page_size=f.page_size,
        as_of=workspace_now(workspace),
    )


@router.get("/users")
async def list_users(
    session: DbSession, principal: Annotated[Principal, Depends(allow(Role.ADMIN))]
) -> UserList:
    rows = await session.execute(
        select(User, Membership)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == principal.workspace_id)
        .order_by(User.username)
    )
    return UserList(
        items=[
            UserOut(
                id=u.id,
                username=u.username,
                display_name=u.display_name,
                role=Role(m.role),
                team=m.team,
                is_active=m.is_active,
                version=m.version,
            )
            for u, m in rows
        ]
    )


def _check_team(role: Role, team: str | None) -> None:
    if role is Role.FACHBEREICH and team is None:
        raise Unprocessable("TEAM_REQUIRED", "Für den Fachbereich ist ein Team erforderlich.")


@router.post("/users", status_code=201)
async def create_user(
    body: UserIn, session: DbSession, key: IdempotencyHeader, principal: AdminChange
) -> CommandOut:
    _check_team(body.role, body.team)

    async def action() -> dict[str, Any]:
        user_id = await session.scalar(
            insert(User)
            .values(
                id=uuid.uuid4(),
                username=body.username,
                display_name=body.display_name,
                password_hash=hash_password(body.password),
            )
            .on_conflict_do_nothing(index_elements=["username"])
            .returning(User.id)
        )
        if user_id is None:
            raise Conflict("USERNAME_TAKEN", "Dieser Benutzername ist nicht verfügbar.")
        session.add(
            Membership(
                workspace_id=principal.workspace_id,
                user_id=user_id,
                role=body.role,
                team=body.team,
                is_active=True,
                version=1,
            )
        )
        await _record(session, principal, "user.created", body.username, role=body.role, team=body.team)
        return {"id": str(user_id), "version": 1}

    return CommandOut.model_validate(await run_once(session, principal, key, "user:create", body, action))


@router.patch("/users/{user_id}")
async def change_user(
    user_id: uuid.UUID, body: UserPatch, session: DbSession, key: IdempotencyHeader, principal: AdminChange
) -> CommandOut:
    _check_team(body.role, body.team)

    async def action() -> dict[str, Any]:
        await lock_workspace(session, principal.workspace_id)
        row = (
            await session.execute(
                select(Membership, User.username)
                .join(User, User.id == Membership.user_id)
                .where(Membership.user_id == user_id, Membership.workspace_id == principal.workspace_id)
                .with_for_update(of=Membership)
            )
        ).first()
        if row is None:
            raise NotFound("Benutzer")
        membership, username = row
        if membership.version != body.expected_version:
            raise Conflict("VERSION_CONFLICT", "Der Benutzer wurde zwischenzeitlich geändert.")
        loses_admin = membership.role == Role.ADMIN and (body.role is not Role.ADMIN or not body.is_active)
        if loses_admin and await _active_admins(session, principal.workspace_id) <= 1:
            raise Conflict("LAST_ADMIN", "Mindestens eine aktive Administration muss erhalten bleiben.")
        before = {"role": membership.role, "team": membership.team, "is_active": membership.is_active}
        membership.role, membership.team = body.role, body.team
        membership.is_active = body.is_active
        membership.version += 1
        if not body.is_active:
            await session.execute(
                delete(Session).where(
                    Session.user_id == user_id, Session.workspace_id == principal.workspace_id
                )
            )
        after = {"role": body.role, "team": body.team, "is_active": body.is_active}
        await _record(session, principal, "user.changed", username, before=before, after=after)
        return {"id": str(user_id), "version": membership.version}

    return CommandOut.model_validate(await run_once(session, principal, key, f"user:{user_id}", body, action))


async def _active_admins(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(Membership)
            .where(
                Membership.workspace_id == workspace_id, Membership.role == Role.ADMIN, Membership.is_active
            )
        )
        or 0
    )


async def _record(
    session: AsyncSession, principal: Principal, action: str, object_id: str, **diff: object
) -> None:
    workspace = await session.get_one(Workspace, principal.workspace_id)
    audit.record(
        session, workspace.id, principal.actor, action, "user", object_id, workspace_now(workspace), **diff
    )


@router.get("/policies")
async def list_policies(session: DbSession, principal: CurrentPrincipal) -> PolicyList:
    rows = await session.scalars(
        select(PolicyVersion)
        .where(PolicyVersion.workspace_id == principal.workspace_id)
        .order_by(PolicyVersion.version.desc())
    )
    return PolicyList(items=[PolicyOut.model_validate(p, from_attributes=True) for p in rows])


@router.post("/policies", status_code=201)
async def create_policy(
    body: PolicyIn, session: DbSession, key: IdempotencyHeader, principal: AdminChange
) -> CommandOut:
    """Adds a version that applies to waits starting from now on. Existing versions never change."""
    if not body.warn_after_seconds < body.breach_after_seconds < body.escalate_after_seconds:
        raise Unprocessable("POLICY_ORDER", "Warnung, Frist und Eskalation müssen aufeinander folgen.")

    async def action() -> dict[str, Any]:
        workspace = await lock_workspace(session, principal.workspace_id)
        latest = await session.scalar(
            select(func.max(PolicyVersion.version)).where(PolicyVersion.workspace_id == workspace.id)
        )
        now = workspace_now(workspace)
        policy = PolicyVersion(
            id=uuid.uuid4(),
            workspace_id=workspace.id,
            version=(latest or 0) + 1,
            valid_from=now,
            **body.model_dump(),
        )
        session.add(policy)
        audit.record(
            session,
            workspace.id,
            principal.actor,
            "policy.created",
            "policy",
            str(policy.version),
            now,
            **body.model_dump(),
        )
        return {"id": str(policy.id), "version": policy.version}

    return CommandOut.model_validate(await run_once(session, principal, key, "policy", body, action))
