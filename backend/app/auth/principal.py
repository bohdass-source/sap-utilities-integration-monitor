"""Sessions, CSRF protection and role checks."""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy import ColumnElement, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.db import DbSession
from app.core.clock import system_now
from app.core.config import get_settings
from app.core.security import hash_token, new_token, same, verify_password
from app.domain.enums import Role
from app.domain.errors import Forbidden, Unauthorized
from app.persistence.models import Membership, Session, Source, User, Workspace
from app.services.audit import Actor


@dataclass(frozen=True)
class Principal:
    session_id: uuid.UUID
    user_id: uuid.UUID
    username: str
    display_name: str
    role: Role
    team: str | None
    workspace_id: uuid.UUID
    csrf_token: str

    @property
    def actor(self) -> Actor:
        return Actor(self.display_name, "USER", self.user_id)


def usable_workspace() -> ColumnElement[bool]:
    """Demo accounts share one known password, so without demo mode their workspaces stay closed."""
    return true() if get_settings().demo_mode else Workspace.profile.is_(None)


async def login(
    session: AsyncSession, username: str, password: str, workspace_key: str | None
) -> tuple[str, Session]:
    user = await session.scalar(select(User).where(User.username == username))
    if not verify_password(user.password_hash if user else None, password) or user is None:
        raise Unauthorized("Benutzername oder Kennwort ist falsch.")
    statement = (
        select(Membership)
        .join(Workspace, Workspace.id == Membership.workspace_id)
        .where(Membership.user_id == user.id, Membership.is_active, usable_workspace())
        .order_by((Workspace.key == "quick").desc(), Workspace.key)
    )
    if workspace_key:
        statement = statement.where(Workspace.key == workspace_key)
    membership = await session.scalar(statement.limit(1))
    if membership is None:
        raise Unauthorized("Benutzername oder Kennwort ist falsch.")
    return await _open_session(session, user.id, membership.workspace_id)


async def switch_workspace(session: AsyncSession, principal: Principal, key: str) -> tuple[str, Session]:
    membership = await session.scalar(
        select(Membership)
        .join(Workspace, Workspace.id == Membership.workspace_id)
        .where(
            Membership.user_id == principal.user_id,
            Membership.is_active,
            Workspace.key == key,
            usable_workspace(),
        )
    )
    if membership is None:
        raise Forbidden("Für diesen Arbeitsbereich fehlt die Berechtigung.")
    await revoke(session, principal.session_id)
    return await _open_session(session, principal.user_id, membership.workspace_id)


async def _open_session(
    session: AsyncSession, user_id: uuid.UUID, workspace_id: uuid.UUID
) -> tuple[str, Session]:
    token = new_token()
    row = Session(
        id=uuid.uuid4(),
        user_id=user_id,
        workspace_id=workspace_id,
        token_hash=hash_token(token),
        csrf_token=new_token(),
        expires_at=system_now() + timedelta(minutes=get_settings().session_ttl_minutes),
    )
    session.add(row)
    await session.flush()
    return token, row


async def revoke(session: AsyncSession, session_id: uuid.UUID) -> None:
    row = await session.get(Session, session_id)
    if row is not None:
        await session.delete(row)


async def resolve(session: AsyncSession, token: str) -> Principal | None:
    row = (
        await session.execute(
            select(Session, User, Membership)
            .join(User, User.id == Session.user_id)
            .join(
                Membership,
                (Membership.user_id == Session.user_id) & (Membership.workspace_id == Session.workspace_id),
            )
            .join(Workspace, Workspace.id == Session.workspace_id)
            .where(
                usable_workspace(),
                Session.token_hash == hash_token(token),
                Session.expires_at > system_now(),
                Membership.is_active,
            )
        )
    ).first()
    if row is None:
        return None
    auth, user, membership = row
    return Principal(
        session_id=auth.id,
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=Role(membership.role),
        team=membership.team,
        workspace_id=auth.workspace_id,
        csrf_token=auth.csrf_token,
    )


async def current_principal(request: Request, session: DbSession) -> Principal:
    token = request.cookies.get(get_settings().cookie_name)
    principal = await resolve(session, token) if token else None
    if principal is None:
        raise Unauthorized()
    return principal


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


def allow(*roles: Role) -> Callable[..., Awaitable[Principal]]:
    async def check(principal: CurrentPrincipal) -> Principal:
        if principal.role not in roles:
            raise Forbidden()
        return principal

    return check


def allow_change(*roles: Role) -> Callable[..., Awaitable[Principal]]:
    """Like ``allow`` but for commands: additionally requires the CSRF token of this session."""

    async def check(
        principal: CurrentPrincipal, x_csrf_token: Annotated[str, Header(max_length=100)] = ""
    ) -> Principal:
        if not same(x_csrf_token, principal.csrf_token):
            raise Forbidden("Die Sicherheitsprüfung ist fehlgeschlagen. Bitte laden Sie die Seite neu.")
        if principal.role not in roles:
            raise Forbidden()
        return principal

    return check


async def service_source(
    session: DbSession, authorization: Annotated[str, Header(max_length=300)] = ""
) -> Source:
    """Machine credentials are separate from user sessions and bound to exactly one source."""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise Unauthorized("Für diese Schnittstelle ist ein Dienstschlüssel erforderlich.")
    source = await session.scalar(select(Source).where(Source.token_hash == hash_token(token)))
    if source is None:
        raise Unauthorized("Der Dienstschlüssel ist ungültig.")
    return source
