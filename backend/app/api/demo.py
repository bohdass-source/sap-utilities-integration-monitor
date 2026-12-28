"""Controlled continuation of demo scenarios. The commands only reach the local simulator."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select

from app.adapters.base import FetchError
from app.adapters.demo import fetch_manifest, simulator_client
from app.api.commands import IdempotencyHeader, run_once
from app.api.db import DbSession
from app.api.schemas import AdvanceIn, CommandOut, ReleaseOut, ScenarioList
from app.auth.principal import Principal, allow, allow_change
from app.core.config import get_settings
from app.domain.enums import Role
from app.domain.errors import AppError, Conflict, NotFound
from app.persistence.models import Source, Workspace
from app.services import audit, jobs
from app.services.processing import lock_workspace

router = APIRouter(prefix="/demo", tags=["Simulation"])


class SimulatorUnavailable(AppError):
    status_code = 503

    def __init__(self) -> None:
        super().__init__("SIMULATOR_UNAVAILABLE", "Der Simulator ist derzeit nicht erreichbar.")


async def _manifest(workspace: Workspace) -> list[dict[str, Any]]:
    """All steps that can be released in this workspace, in order."""
    if not get_settings().demo_mode or workspace.profile is None or workspace.clock_mode != "demo":
        return []
    try:
        async with simulator_client() as client:
            manifest = await fetch_manifest(client, workspace.profile, workspace.seed or 0)
    except FetchError as error:
        raise SimulatorUnavailable from error
    releases: list[dict[str, Any]] = manifest["releases"]
    return releases


def _next_steps(workspace: Workspace, releases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    done = {key.split(":")[0]: int(key.split(":")[1]) for key in workspace.demo_releases}
    return [r for r in releases if r["step"] == done.get(r["scenario"], 0) + 1]


async def next_release(workspace: Workspace, process_key: str) -> ReleaseOut | None:
    """The case page has to work without the simulator, so an outage only hides the button."""
    try:
        releases = await _manifest(workspace)
    except SimulatorUnavailable:
        return None
    for release in _next_steps(workspace, releases):
        if release["process_id"] == process_key:
            return ReleaseOut.model_validate(release)
    return None


@router.get("/scenarios")
async def scenarios(
    session: DbSession, principal: Annotated[Principal, Depends(allow(Role.ADMIN))]
) -> ScenarioList:
    workspace = await session.get_one(Workspace, principal.workspace_id)
    steps = _next_steps(workspace, await _manifest(workspace))
    return ScenarioList(items=[ReleaseOut.model_validate(r) for r in steps])


@router.post("/scenarios/{scenario_id}/advance")
async def advance(
    scenario_id: str,
    body: AdvanceIn,
    session: DbSession,
    key: IdempotencyHeader,
    principal: Annotated[Principal, Depends(allow_change(Role.ADMIN))],
) -> CommandOut:
    async def action() -> dict[str, Any]:
        workspace = await lock_workspace(session, principal.workspace_id)
        if workspace.clock_mode != "demo" or workspace.demo_now is None:
            raise Conflict("NO_DEMO_CLOCK", "Szenarien lassen sich nur in der Demozeit fortsetzen.")
        releases = await _manifest(workspace)
        release = next((r for r in _next_steps(workspace, releases) if r["scenario"] == scenario_id), None)
        if release is None:
            raise NotFound("Nächster Szenarioschritt")
        parsed = ReleaseOut.model_validate(release)
        if parsed.step != body.expected_step:
            raise Conflict("VERSION_CONFLICT", "Das Szenario wurde zwischenzeitlich fortgesetzt.")
        workspace.demo_now = max(workspace.demo_now, parsed.clock)
        workspace.demo_releases = [*workspace.demo_releases, f"{scenario_id}:{parsed.step}"]
        # Every healthy source is read again, otherwise the later demo time would look like lost visibility.
        # A source of a released step is read in any case: it may have failed when the step was new.
        released = [r for r in releases if f"{r['scenario']}:{r['step']}" in workspace.demo_releases]
        needed = {source for r in released for source in r["sources"]}
        for source in await session.scalars(
            select(Source).where(
                Source.workspace_id == workspace.id,
                Source.adapter == "demo",
                or_(Source.last_error_code.is_(None), Source.source_key.in_(needed)),
            )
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
        await run_once(session, principal, key, f"advance:{scenario_id}", body, action)
    )
