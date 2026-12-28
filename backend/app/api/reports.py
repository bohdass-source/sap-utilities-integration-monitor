import hashlib
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import undefer

from app.api import views
from app.api.commands import IdempotencyHeader, run_once
from app.api.db import DbSession
from app.api.schemas import ReportIn, ReportOut, ReportPage
from app.auth.principal import CurrentPrincipal, Principal, allow_change
from app.core.clock import workspace_now
from app.domain.catalog import load_catalog
from app.domain.enums import Role
from app.domain.errors import NotFound, Unprocessable
from app.persistence.db import snapshot
from app.persistence.models import Incident, Process, Report, Source, User, Workspace
from app.reports import labels
from app.reports.build import RENDERERS, ReportData, stamp
from app.services import audit, queries
from app.services.freshness import freshness
from app.services.queries import Filters, ListQuery, Scope

router = APIRouter(prefix="/reports", tags=["Berichte"])

FILTER_LABELS = {
    "from": "Zeitraum ab (einschließlich)", "to": "Zeitraum bis (ausschließlich)", "source": "Quelle",
    "interface": "Schnittstelle", "team": "Team", "process_type": "Prozess", "partner": "Marktpartner",
    "sender": "Absender", "receiver": "Empfänger", "status": "Störungsstatus", "priority": "Priorität",
    "code": "Fehlerart", "q": "Suche",
}  # fmt: skip


def _filter_value(name: str, value: str) -> str:
    if name in ("from", "to"):
        return stamp(datetime.fromisoformat(value))
    return {**labels.INCIDENT_STATUS, **labels.PRIORITY}.get(value, value)


def _duration(figure: dict[str, Any]) -> str:
    if figure["median_seconds"] is None:
        return f"Keine Daten (offen: {figure['open_intervals']})"
    median, p95 = figure["median_seconds"] / 60, figure["p95_seconds"] / 60
    size, still_open = figure["sample_size"], figure["open_intervals"]
    return f"Median {median:.0f} Min., p95 {p95:.0f} Min., Stichprobe {size}, offen {still_open}"


def _figures(f: dict[str, Any], listed: int) -> list[tuple[str, str]]:
    technical = f["technical_failure"]
    rate = "Keine Daten"
    if technical["rate"] is not None:
        rate = f"{technical['rate'] * 100:.2f} %".replace(".", ",")
        rate += f" ({technical['failed']} von {technical['failed'] + technical['completed']})"
    return [
        ("Aufgeführte Störungen", str(listed)),
        ("Aktive Störungen", str(f["active_incidents"])),
        ("Davon kritisch", str(f["critical_incidents"])),
        ("Überfällige Antworten", str(f["overdue_waits"])),
        ("Verletzte interne Fristen", str(f["violated_deadlines"])),
        ("Technische Fehlerquote abgeschlossener Nachrichten", rate),
        ("Vorgänge mit ausstehender Antwort", str(f["processes"]["WAITING_FOR_REPLY"])),
        ("Fachlich abgelehnte Vorgänge", str(f["processes"]["REJECTED"])),
        ("Vorgänge mit unbekanntem Ergebnis", str(f["processes"]["UNKNOWN"])),
        ("Wiederholte Zustellungen", str(f["redeliveries"])),
        ("Zeit bis zur ersten Zuweisung", _duration(f["time_to_assign"])),
        ("Zeit bis zur ersten Lösung", _duration(f["time_to_resolve"])),
    ]


@router.post("", status_code=201)
async def create_report(
    body: ReportIn,
    session: DbSession,
    key: IdempotencyHeader,
    principal: Annotated[
        Principal,
        Depends(allow_change(Role.ADMIN, Role.SAP_CONSULTANT, Role.IT_SUPPORT, Role.FACHBEREICH)),
    ],
) -> ReportOut:
    try:
        f = Filters.model_validate({k: v for k, v in body.filters.items() if v not in (None, "")})
    except ValidationError as error:
        raise Unprocessable("INVALID_FILTER", "Mindestens ein Filter ist ungültig.") from error

    async def action() -> dict[str, Any]:
        scope = Scope.of(principal)
        # The stored report cannot be corrected later, so all of its parts come from the same moment.
        async with snapshot() as state:
            workspace = await state.get_one(Workspace, principal.workspace_id)
            now = workspace_now(workspace)
            rows = list(
                await state.execute(
                    queries.incidents(f, scope, *views.INCIDENT_COLUMNS).order_by(
                        queries.priority_rank, Incident.opened_at, Incident.id
                    )
                )
            )
            figures = await queries.figures(state, f, scope)
            source_rows = select(Source).where(Source.workspace_id == workspace.id)
            if scope.team:
                source_rows = source_rows.where(
                    Source.id.in_(queries.processes(Filters(), scope, Process.source_id))
                )
            sources = list(await state.scalars(source_rows.order_by(Source.source_key)))
        used = f.model_dump(mode="json", by_alias=True, exclude_none=True)
        report_id = uuid.uuid4()
        report_key = f"BER-{report_id.hex[:10].upper()}"
        data = ReportData(
            key=report_key,
            workspace=workspace.name,
            simulation=workspace.profile is not None,
            scope=f"Nur Team {scope.team}" if scope.team else "Gesamter Arbeitsbereich",
            as_of=now,
            filters=[(FILTER_LABELS[k], _filter_value(k, v)) for k, v in used.items()],
            figures=_figures(figures, len(rows)),
            sources=[
                (
                    s.source_key,
                    f"{labels.FRESHNESS[freshness(s, now)]}, "
                    f"zuletzt gelesen: {stamp(s.last_success_at) or 'nie'}",
                )
                for s in sources
            ],
            rule_version=load_catalog().version,
            rows=[
                (
                    i.incident_key, labels.INCIDENT_STATUS[i.status], labels.PRIORITY[i.priority],
                    i.category, i.title, process, process_type,
                    interface, i.owner_team, i.occurrence_count, i.opened_at, i.first_resolved_at,
                    i.recovered_at,
                )
                for i, process, process_type, _, interface, _, _ in rows
            ],
        )  # fmt: skip
        render, media_type = RENDERERS[body.format]
        content = render(data)
        suffix = "-simulation" if data.simulation else ""
        report = Report(
            id=report_id,
            workspace_id=workspace.id,
            report_key=report_key,
            format=body.format,
            filters=used,
            summary={"incidents": len(rows), **figures},
            team_scope=scope.team,
            as_of=now,
            filename=f"stoerungsbericht-{report_key.lower()}{suffix}.{body.format}",
            media_type=media_type,
            content=content,
            sha256=hashlib.sha256(content).hexdigest(),
            created_by=principal.user_id,
            created_at=now,
        )
        session.add(report)
        audit.record(
            session,
            workspace.id,
            principal.actor,
            "report.created",
            "report",
            report_key,
            now,
            format=body.format,
            filters=used,
            incidents=len(rows),
        )
        return _out(report, principal.display_name).model_dump(mode="json")

    return ReportOut.model_validate(
        await run_once(session, principal, key, "report", body, action, changes_demo_state=False)
    )


def _out(report: Report, author: str) -> ReportOut:
    return ReportOut(
        id=report.id,
        report_id=report.report_key,
        format=report.format,
        filename=report.filename,
        filters=report.filters,
        summary=report.summary,
        as_of=report.as_of,
        created_at=report.created_at,
        created_by=author,
        team_scope=report.team_scope,
        sha256=report.sha256,
    )


def _visible(principal: Principal) -> list[Any]:
    """The restricted role sees only reports that were built with its own team scope."""
    scope = Scope.of(principal)
    where = [Report.workspace_id == scope.workspace_id]
    if scope.team is not None:
        where.append(Report.team_scope == scope.team)
    return where


@router.get("")
async def list_reports(f: ListQuery, session: DbSession, principal: CurrentPrincipal) -> ReportPage:
    workspace = await session.get_one(Workspace, principal.workspace_id)
    where = _visible(principal)
    total = await queries.count(session, select(Report.id).where(*where))
    rows = await session.execute(
        select(Report, User.display_name)
        .join(User, User.id == Report.created_by)
        .where(*where)
        .order_by(Report.recorded_at.desc(), Report.id)
        .limit(f.page_size)
        .offset((f.page - 1) * f.page_size)
    )
    return ReportPage(
        items=[_out(report, author) for report, author in rows],
        total=total,
        page=f.page,
        page_size=f.page_size,
        as_of=workspace_now(workspace),
    )


async def _find(session: Any, principal: Principal, report_id: uuid.UUID, *options: Any) -> Report:
    report = await session.scalar(
        select(Report).where(Report.id == report_id, *_visible(principal)).options(*options)
    )
    if report is None:
        raise NotFound("Bericht")
    assert isinstance(report, Report)
    return report


@router.get("/{report_id}")
async def get_report(report_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal) -> ReportOut:
    report = await _find(session, principal, report_id)
    author = await session.scalar(select(User.display_name).where(User.id == report.created_by))
    return _out(report, author or "Unbekannt")


@router.get(
    "/{report_id}/download",
    response_class=Response,
    responses={
        200: {
            "content": {kind.partition(";")[0]: {} for _, kind in RENDERERS.values()},
            "description": "Berichtsdatei",
        }
    },
)
async def download(report_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal) -> Response:
    report = await _find(session, principal, report_id, undefer(Report.content))
    return Response(
        report.content,
        media_type=report.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{report.filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
