"""Controlled continuation of demo scenarios. The commands only reach the local simulator."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.adapters.base import FetchError
from app.adapters.demo import fetch_manifest, simulator_client
from app.api.commands import IdempotencyHeader, run_once
from app.api.db import DbSession
from app.api.schemas import CommandOut, ReleaseOut, ScenarioList
from app.auth.principal import Principal, allow, allow_change
from app.core.config import get_settings
from app.domain.enums import Role
from app.domain.errors import AppError, Conflict, NotFound
from app.persistence.models import Source, Workspace
from app.services import audit, jobs
from app.services.processing import lock_workspace

router = APIRouter(prefix="/demo", tags=["Simulation"])


async def _releases(workspace: Workspace) -> list[dict[str, Any]]:
    """Next possible step per scenario."""
    if not get_settings().demo_mode or workspace.profile is None or workspace.clock_mode != "demo":
        return []
    try:
        async with simulator_client() as client:
            manifest = await fetch_manifest(client, workspace.profile, workspace.seed or 0)
    except FetchError:
        return []
    done = {key.split(":")[0]: int(key.split(":")[1]) for key in workspace.demo_releases}
    return [r for r in manifest["releases"] if r["step"] == done.get(r["scenario"], 0) + 1]


async def next_release(workspace: Workspace, process_key: str) -> ReleaseOut | None:
    for release in await _releases(workspace):
        if release["process_id"] == process_key:
            return ReleaseOut.model_validate(release)
    return None


@router.get("/scenarios")
async def scenarios(
    session: DbSession, principal: Annotated[Principal, Depends(allow(Role.ADMIN))]
) -> ScenarioList:
    workspace = await session.get_one(Workspace, principal.workspace_id)
    return ScenarioList(items=[ReleaseOut.model_validate(r) for r in await _releases(workspace)])


@router.post("/scenarios/{scenario_id}/advance")
async def advance(
    scenario_id: str,
    session: DbSession,
    key: IdempotencyHeader,
    principal: Annotated[Principal, Depends(allow_change(Role.ADMIN))],
) -> CommandOut:
    async def action() -> dict[str, Any]:
        workspace = await lock_workspace(session, principal.workspace_id)
        if workspace.clock_mode != "demo" or workspace.demo_now is None:
            raise Conflict("NO_DEMO_CLOCK", "Szenarien lassen sich nur in der Demozeit fortsetzen.")
        release = next((r for r in await _releases(workspace) if r["scenario"] == scenario_id), None)
        if release is None:
            raise NotFound("Nächster Szenarioschritt")
        parsed = ReleaseOut.model_validate(release)
        workspace.demo_now = max(workspace.demo_now, parsed.clock)
        workspace.demo_releases = [*workspace.demo_releases, f"{scenario_id}:{parsed.step}"]
        # Every healthy source is read again, otherwise the later demo time would look like lost visibility.
        for source in await session.scalars(
            select(Source).where(Source.workspace_id == workspace.id, Source.last_error_code.is_(None))
        ):
            await jobs.enqueue_collect(session, source)
        audit.record(
            session,
            workspace.id,
            principal.actor,
            "demo.scenario_advanced",
            "scenario",
            scenario_id,
            workspace.demo_now,
            step=parsed.step,
            label=parsed.label_de,
        )
        return {"id": f"{scenario_id}:{parsed.step}"}

    if not get_settings().demo_mode:
        raise AppError("DEMO_DISABLED", "Die Simulation ist nicht aktiv.")
    return CommandOut.model_validate(
        await run_once(session, principal, key, f"advance:{scenario_id}", None, action)
    )
