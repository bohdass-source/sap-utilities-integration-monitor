from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.commands import limiter
from app.api.db import DbSession
from app.api.schemas import LoginIn, LoginOptions, MeOut, OkOut, WorkspaceIn, WorkspaceRef
from app.auth import principal as auth
from app.auth.principal import CurrentPrincipal, Principal, allow_change
from app.core.clock import workspace_now
from app.core.config import get_settings
from app.domain.enums import Role
from app.persistence.models import Membership, Workspace
from app.services import audit

router = APIRouter(prefix="/auth", tags=["Sitzung"])


@router.get("/options", summary="What the sign-in page may show before anyone has signed in")
async def options() -> LoginOptions:
    return LoginOptions(demo=get_settings().demo_mode)


async def _me(session: AsyncSession, principal: Principal) -> MeOut:
    rows = list(
        await session.scalars(
            select(Workspace)
            .join(Membership, Membership.workspace_id == Workspace.id)
            .where(Membership.user_id == principal.user_id, Membership.is_active, auth.usable_workspace())
            .order_by(Workspace.key)
        )
    )
    current = next(w for w in rows if w.id == principal.workspace_id)

    def ref(w: Workspace) -> WorkspaceRef:
        return WorkspaceRef(key=w.key, name=w.name, profile=w.profile)

    return MeOut(
        user_id=principal.user_id,
        username=principal.username,
        display_name=principal.display_name,
        role=principal.role,
        team=principal.team,
        csrf_token=principal.csrf_token,
        workspace=ref(current),
        workspaces=[ref(w) for w in rows],
        simulation=current.profile is not None,
        clock_mode=current.clock_mode,
        now=workspace_now(current),
    )


def _set_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        settings.cookie_name,
        token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        path="/",
    )


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response, session: DbSession) -> MeOut:
    limit = get_settings().login_rate_per_minute
    limiter.check(f"login:{body.username.lower()}", limit)
    limiter.check("login:*", limit * 10)
    token, row = await auth.login(session, body.username, body.password, body.workspace)
    principal = await auth.resolve(session, token)
    assert principal is not None
    workspace = await session.get_one(Workspace, row.workspace_id)
    audit.record(
        session,
        workspace.id,
        principal.actor,
        "session.opened",
        "user",
        principal.username,
        workspace_now(workspace),
    )
    _set_cookie(response, token)
    return await _me(session, principal)


@router.post("/logout")
async def logout(
    response: Response,
    session: DbSession,
    principal: Annotated[Principal, Depends(allow_change(*Role))],
) -> OkOut:
    await auth.revoke(session, principal.session_id)
    response.delete_cookie(get_settings().cookie_name, path="/")
    return OkOut()


@router.get("/me")
async def me(session: DbSession, principal: CurrentPrincipal) -> MeOut:
    return await _me(session, principal)


@router.post("/workspace")
async def switch(
    body: WorkspaceIn,
    response: Response,
    session: DbSession,
    principal: Annotated[Principal, Depends(allow_change(*Role))],
) -> MeOut:
    token, _ = await auth.switch_workspace(session, principal, body.workspace)
    fresh = await auth.resolve(session, token)
    assert fresh is not None
    _set_cookie(response, token)
    return await _me(session, fresh)
