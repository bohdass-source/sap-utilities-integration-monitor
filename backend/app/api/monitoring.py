import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import and_, exists, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import views
from app.api.commands import IdempotencyHeader, run_once
from app.api.db import DbSession
from app.api.demo import next_release
from app.api.schemas import (
    AcknowledgeIn,
    AnalysisOut,
    AttemptOut,
    CauseRow,
    CommandOut,
    ConnectorState,
    DeadlinePage,
    FieldDifference,
    Figures,
    InterfaceDetail,
    InterfaceItem,
    InterfaceList,
    InterfaceRow,
    LinkIn,
    MessageDetail,
    MessagePage,
    MetaOut,
    OverviewOut,
    ProcessDetail,
    ProcessPage,
    QuarantineOut,
    Ref,
    RejectedOut,
    Series,
    SourceState,
    StepOut,
    TimelineOut,
    UnlinkedPage,
)
from app.auth.principal import CurrentPrincipal, Principal, allow, allow_change
from app.core.clock import workspace_now
from app.core.config import get_settings
from app.domain.catalog import get_rule, load_catalog
from app.domain.enums import LinkState, ProcessType, Role, Team
from app.domain.errors import Conflict, NotFound
from app.domain.steps import step_label
from app.persistence.models import (
    Checkpoint,
    Deadline,
    FetchAttempt,
    InboxEvent,
    Incident,
    IncidentAffected,
    Interface,
    Job,
    Message,
    Observation,
    Partner,
    Process,
    ProcessStep,
    Quarantine,
    RejectedEntry,
    Source,
    Workspace,
)
from app.services import processing, queries, sources
from app.services.freshness import NEVER, freshness
from app.services.queries import ACTIVE, FilterQuery, Filters, ListQuery, Scope

router = APIRouter(tags=["Überwachung"])
TECHNICAL_READERS = (Role.ADMIN, Role.SAP_CONSULTANT, Role.IT_SUPPORT, Role.AUDITOR)

ADAPTER_NOTES = {
    "demo": "Lokale Simulation. Technischer und fachlicher Status liegen vor.",
    "push": "Ereignisse werden vom Quellsystem gesendet.",
    "jsonl": "Dateiimport. Kein laufender Abruf.",
    "cloud_integration": "Nur technische Metadaten. Fachliche Antworten und MaLo-Angaben fehlen.",
}


async def _workspace(session: AsyncSession, principal: Principal) -> Workspace:
    return await session.get_one(Workspace, principal.workspace_id)


@router.get("/meta")
async def meta(session: DbSession, principal: CurrentPrincipal) -> MetaOut:
    async def refs(model: Any, key: Any) -> list[Ref]:
        statement = select(key, model.name).where(model.workspace_id == principal.workspace_id)
        return [Ref(key=k, name=n) for k, n in await session.execute(statement.order_by(key))]

    return MetaOut(
        sources=await refs(Source, Source.source_key),
        interfaces=await refs(Interface, Interface.interface_key),
        partners=await refs(Partner, Partner.partner_key),
        teams=[team.value for team in Team],
        process_types=[kind.value for kind in ProcessType],
        rules=[Ref(key=rule.code, name=rule.title_de) for rule in load_catalog().rules],
    )


@router.get("/overview")
async def overview(f: FilterQuery, session: DbSession, principal: CurrentPrincipal) -> OverviewOut:
    scope, workspace = Scope.of(principal), await _workspace(session, principal)
    now = workspace_now(workspace)
    queue = await session.execute(
        queries.incidents(f.model_copy(update={"status": ACTIVE}), scope, *views.INCIDENT_COLUMNS)
        .order_by(queries.priority_rank, Incident.opened_at, Incident.id)
        .limit(10)
    )
    source_rows = select(Source).where(Source.workspace_id == workspace.id).order_by(Source.source_key)
    if scope.team is not None:
        visible = queries.processes(Filters(), scope, Process.source_id)
        source_rows = source_rows.where(Source.id.in_(visible))
    if f.source:
        source_rows = source_rows.where(Source.source_key == f.source)
    return OverviewOut(
        as_of=now,
        figures=Figures.model_validate(await queries.figures(session, f, scope)),
        series=Series.model_validate(await queries.message_series(session, f, scope, now)),
        sources=[
            SourceState(
                source=s.source_key,
                name=s.name,
                freshness=freshness(s, now),
                last_success_at=s.last_success_at,
                last_error_code=s.last_error_code,
            )
            for s in await session.scalars(source_rows)
        ],
        queue=[views.incident_item(row) for row in queue],
    )


@router.get("/messages")
async def list_messages(f: ListQuery, session: DbSession, principal: CurrentPrincipal) -> MessagePage:
    scope, workspace = Scope.of(principal), await _workspace(session, principal)
    rows, total = await queries.page(
        session,
        queries.messages(f, scope, *views.MESSAGE_COLUMNS),
        f,
        {
            "first_observed_at": Message.first_observed_at,
            "last_observed_at": Message.last_observed_at,
            "technical_status": Message.technical_status,
            "message_id": Message.message_id,
        },
        "first_observed_at",
        Message.id,
    )
    return MessagePage(
        items=[views.message_item(row) for row in rows],
        total=total,
        page=f.page,
        page_size=f.page_size,
        as_of=workspace_now(workspace),
    )


@router.get("/messages/{message_id}")
async def get_message(
    message_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> MessageDetail:
    scope = Scope.of(principal)
    row = (
        await session.execute(
            queries.messages(Filters(), scope, *views.MESSAGE_COLUMNS).where(Message.id == message_id)
        )
    ).first()
    if row is None:
        raise NotFound("Nachricht")
    message = row[0]
    return MessageDetail(
        message=views.message_item(row),
        observations=await views.observation_items(
            session,
            Observation.workspace_id == message.workspace_id,
            Observation.source_id == message.source_id,
            Observation.message_id == message.message_id,
            # A collective message can carry events of a process that this user may not see.
            true()
            if scope.team is None
            else and_(Observation.process_id.is_not(None), scope.processes(Observation.process_id)),
        ),
    )


@router.get("/processes")
async def list_processes(f: ListQuery, session: DbSession, principal: CurrentPrincipal) -> ProcessPage:
    scope, workspace = Scope.of(principal), await _workspace(session, principal)
    rows, total = await queries.page(
        session,
        queries.processes(f, scope, *views.process_columns(scope)),
        f,
        {
            "last_event_at": Process.last_event_at,
            "started_at": Process.started_at,
            "process_id": Process.process_key,
            "business_status": Process.business_status,
        },
        "last_event_at",
        Process.id,
    )
    return ProcessPage(
        items=[views.process_item(row) for row in rows],
        total=total,
        page=f.page,
        page_size=f.page_size,
        as_of=workspace_now(workspace),
    )


@router.get("/processes/{process_id}")
async def get_process(process_id: str, session: DbSession, principal: CurrentPrincipal) -> ProcessDetail:
    scope, workspace = Scope.of(principal), await _workspace(session, principal)
    process = await queries.find_process(session, scope, process_id)
    now = workspace_now(workspace)
    row = (
        await session.execute(
            queries.processes(Filters(), scope, *views.process_columns(scope)).where(Process.id == process.id)
        )
    ).one()
    error_text = await session.scalar(
        select(Observation.error_text)
        .where(Observation.process_id == process.id, Observation.error_text.is_not(None))
        .order_by(Observation.occurred_at.desc(), Observation.event_id.desc())
        .limit(1)
    )
    steps = await session.scalars(
        select(ProcessStep).where(ProcessStep.process_id == process.id).order_by(ProcessStep.started_at)
    )
    deadlines = await session.execute(
        queries.deadlines(Filters(), scope, *views.DEADLINE_COLUMNS)
        .where(Deadline.process_id == process.id)
        .order_by(Deadline.started_at)
    )
    incidents = await session.execute(
        queries.incidents(Filters(), scope, *views.INCIDENT_COLUMNS)
        .where(Incident.process_id == process.id)
        .order_by(Incident.opened_at.desc(), Incident.episode_no.desc())
    )
    outages = await session.execute(
        queries.incidents(Filters(status=queries.ACTIVE), scope, *views.INCIDENT_COLUMNS).where(
            Incident.recovered_at.is_(None),
            exists().where(
                IncidentAffected.incident_id == Incident.id, IncidentAffected.process_id == process.id
            ),
        )
    )
    return ProcessDetail(
        process=views.process_item(row),
        last_http_status=process.last_http_status,
        last_error_code=process.last_error_code,
        last_error=error_text if process.last_error_code else None,
        malo_id_known=process.malo_id_known,
        needs_review=process.needs_review,
        completed_at=process.completed_at,
        steps=[
            StepOut(
                operation_id=s.operation_id,
                step=s.step,
                step_label=step_label(s.step),
                state=s.state,
                attempts=s.attempts,
                started_at=s.started_at,
                ended_at=s.ended_at,
            )
            for s in steps
        ],
        deadlines=[views.deadline_item(d, now) for d in deadlines],
        incidents=[views.incident_item(i) for i in incidents],
        source_incidents=[views.incident_item(i) for i in outages],
        demo_release=(
            await next_release(workspace, process.process_key) if principal.role is Role.ADMIN else None
        ),
    )


@router.get("/processes/{process_id}/timeline")
async def timeline(process_id: str, session: DbSession, principal: CurrentPrincipal) -> TimelineOut:
    process = await queries.find_process(session, Scope.of(principal), process_id)
    return TimelineOut(items=await views.observation_items(session, Observation.process_id == process.id))


@router.get("/deadlines")
async def list_deadlines(f: ListQuery, session: DbSession, principal: CurrentPrincipal) -> DeadlinePage:
    scope, workspace = Scope.of(principal), await _workspace(session, principal)
    now = workspace_now(workspace)
    rows, total = await queries.page(
        session,
        queries.deadlines(f, scope, *views.DEADLINE_COLUMNS),
        f,
        {"breach_at": Deadline.breach_at, "started_at": Deadline.started_at, "state": Deadline.state},
        "breach_at",
        Deadline.id,
    )
    return DeadlinePage(
        items=[views.deadline_item(row, now) for row in rows],
        total=total,
        page=f.page,
        page_size=f.page_size,
        as_of=now,
    )


@router.get("/analysis")
async def analysis(f: FilterQuery, session: DbSession, principal: CurrentPrincipal) -> AnalysisOut:
    scope, workspace = Scope.of(principal), await _workspace(session, principal)
    base = f.model_copy(update={"status": None, "q": None})
    active = Incident.status.in_(("OPEN", "ACKNOWLEDGED", "IN_PROGRESS"))
    causes = await session.execute(
        queries.incidents(
            base,
            scope,
            Incident.rule_code,
            func.count().filter(active),
            func.count(),
            func.sum(Incident.occurrence_count),
        )
        .group_by(Incident.rule_code)
        .order_by(func.count().desc(), Incident.rule_code)
    )
    failed = func.count().filter(Message.technical_status == "FAILED")
    completed = func.count().filter(Message.technical_status == "COMPLETED")
    interfaces = await session.execute(
        queries.messages(
            base.model_copy(update={"code": None, "priority": None}),
            scope,
            Interface.interface_key,
            Interface.name,
            func.count(),
            failed,
            completed,
        )
        .where(Message.interface_id.is_not(None))
        .group_by(Interface.interface_key, Interface.name)
        .order_by(failed.desc(), Interface.interface_key)
    )
    return AnalysisOut(
        as_of=workspace_now(workspace),
        causes=[
            CauseRow(
                code=code,
                title=get_rule(code).title_de,
                category=get_rule(code).category,
                owner_team=get_rule(code).owner,
                active=n_active,
                total=total,
                occurrences=occurrences,
            )
            for code, n_active, total, occurrences in causes
        ],
        interfaces=[
            InterfaceRow(
                interface_id=key,
                name=name,
                messages=total,
                failed=bad,
                completed=good,
                rate=bad / (bad + good) if bad + good else None,
            )
            for key, name, total, bad, good in interfaces
        ],
    )


# --- interfaces and collection --------------------------------------------------------------------


async def _interface_items(session: AsyncSession, workspace: Workspace, *where: Any) -> list[InterfaceItem]:
    now = workspace_now(workspace)
    rows = await session.execute(
        select(
            Interface,
            Source,
            func.count(Message.id),
            func.count(Message.id).filter(Message.technical_status == "FAILED"),
        )
        .join(Source, Source.id == Interface.source_id)
        .outerjoin(Message, Message.interface_id == Interface.id)
        .where(Interface.workspace_id == workspace.id, *where)
        .group_by(Interface.id, Source.id)
        .order_by(Interface.interface_key)
    )
    return [
        InterfaceItem(
            id=i.id,
            interface_id=i.interface_key,
            name=i.name,
            sender_role=i.sender_role,
            receiver_role=i.receiver_role,
            source=s.source_key,
            source_name=s.name,
            system_kind=s.system_kind,
            freshness=freshness(s, now),
            last_success_at=s.last_success_at,
            last_attempt_at=s.last_attempt_at,
            last_error_code=s.last_error_code,
            last_http_status=s.last_http_status,
            message_count=total,
            failed_count=failed,
            capabilities_note=ADAPTER_NOTES.get(s.adapter, ""),
        )
        for i, s, total, failed in rows
    ]


@router.get("/interfaces")
async def list_interfaces(
    session: DbSession, principal: Annotated[Principal, Depends(allow(*TECHNICAL_READERS))]
) -> InterfaceList:
    workspace = await _workspace(session, principal)
    counts = {
        status: number
        for status, number in await session.execute(
            select(Job.status, func.count())
            .where(Job.workspace_id == workspace.id, Job.status != "DONE")
            .group_by(Job.status)
        )
    }
    unreadable = select(RejectedEntry, Source.source_key).join(Source, Source.id == RejectedEntry.source_id)
    unreadable = unreadable.where(
        RejectedEntry.workspace_id == workspace.id, RejectedEntry.acknowledged_at.is_(None)
    )
    return InterfaceList(
        items=await _interface_items(session, workspace),
        rejected=[
            RejectedOut(
                id=entry.id,
                source=source,
                reference=entry.reference,
                error=entry.error,
                occurred_at=None if entry.occurred_at == NEVER else entry.occurred_at,
                recorded_at=entry.recorded_at,
            )
            for entry, source in await session.execute(
                unreadable.order_by(RejectedEntry.occurred_at, RejectedEntry.id).limit(100)
            )
        ],
        rejected_total=await queries.count(session, unreadable),
        connectors=[
            ConnectorState(
                name="SAP Cloud Integration, Message Processing Logs",
                configured=get_settings().cpi_live_enabled,
                note_de=ADAPTER_NOTES["cloud_integration"],
            )
        ],
        dead_jobs=counts.get("DEAD", 0),
        pending_jobs=counts.get("PENDING", 0) + counts.get("LEASED", 0),
        as_of=workspace_now(workspace),
    )


@router.get("/interfaces/{interface_id}")
async def get_interface(
    interface_id: uuid.UUID,
    session: DbSession,
    principal: Annotated[Principal, Depends(allow(*TECHNICAL_READERS))],
) -> InterfaceDetail:
    workspace = await _workspace(session, principal)
    items = await _interface_items(session, workspace, Interface.id == interface_id)
    if not items:
        raise NotFound("Schnittstelle")
    source_id = (await session.get_one(Interface, interface_id)).source_id
    checkpoint = await session.scalar(select(Checkpoint).where(Checkpoint.source_id == source_id))
    attempts = await session.scalars(
        select(FetchAttempt)
        .where(FetchAttempt.source_id == source_id)
        .order_by(FetchAttempt.recorded_at.desc())
        .limit(20)
    )
    return InterfaceDetail(
        interface=items[0],
        checkpoint_position=checkpoint.high_water if checkpoint else None,
        checkpoint_at=checkpoint.watermark_at if checkpoint else None,
        attempts=[AttemptOut.model_validate(a, from_attributes=True) for a in attempts],
    )


@router.post("/interfaces/{interface_id}/refresh")
async def refresh_interface(
    interface_id: uuid.UUID,
    session: DbSession,
    key: IdempotencyHeader,
    principal: Annotated[Principal, Depends(allow_change(Role.ADMIN, Role.SAP_CONSULTANT, Role.IT_SUPPORT))],
) -> CommandOut:
    """Reads the available facts again. No business message is sent or repeated."""

    async def action() -> dict[str, Any]:
        source = await session.scalar(
            select(Source)
            .join(Interface, Interface.source_id == Source.id)
            .where(Interface.id == interface_id, Interface.workspace_id == principal.workspace_id)
            .with_for_update(of=Source)
        )
        if source is None:
            raise NotFound("Schnittstelle")
        workspace = await _workspace(session, principal)
        await sources.request_reading(session, workspace, source, principal.actor)
        return {"id": str(interface_id)}

    return CommandOut.model_validate(
        await run_once(session, principal, key, f"refresh:{interface_id}", None, action)
    )


@router.post("/rejected/{entry_id}/acknowledge")
async def acknowledge_rejected(
    entry_id: uuid.UUID,
    body: AcknowledgeIn,
    session: DbSession,
    key: IdempotencyHeader,
    principal: Annotated[Principal, Depends(allow_change(Role.ADMIN, Role.SAP_CONSULTANT, Role.IT_SUPPORT))],
) -> CommandOut:
    """Somebody checked the entry in the source system. Deadlines behind it can be judged again."""

    async def action() -> dict[str, Any]:
        entry = await session.scalar(
            select(RejectedEntry).where(
                RejectedEntry.id == entry_id, RejectedEntry.workspace_id == principal.workspace_id
            )
        )
        if entry is None:
            raise NotFound("Eintrag")
        workspace = await _workspace(session, principal)
        source = await session.get_one(Source, entry.source_id)
        done = await sources.accept_rejected(
            session, workspace, source, [entry.reference], principal.actor, body.reason
        )
        if not done:
            raise Conflict("ALREADY_ACKNOWLEDGED", "Der Eintrag wurde bereits geprüft.")
        return {"id": str(entry_id)}

    return CommandOut.model_validate(
        await run_once(session, principal, key, f"rejected:{entry_id}", body, action)
    )


# --- unlinked and quarantined events --------------------------------------------------------------


@router.get("/observations/unlinked")
async def unlinked(
    f: ListQuery, session: DbSession, principal: Annotated[Principal, Depends(allow(*TECHNICAL_READERS))]
) -> UnlinkedPage:
    workspace = await _workspace(session, principal)
    where = [Observation.workspace_id == workspace.id, Observation.link_state != LinkState.LINKED]
    if f.from_:
        where.append(Observation.occurred_at >= f.from_)
    if f.to:
        where.append(Observation.occurred_at < f.to)
    total = await session.scalar(select(func.count()).select_from(Observation).where(*where)) or 0
    ids = list(
        await session.scalars(
            select(Observation.id)
            .where(*where)
            .order_by(Observation.occurred_at.desc(), Observation.id)
            .limit(f.page_size)
            .offset((f.page - 1) * f.page_size)
        )
    )
    items = await views.observation_items(session, Observation.id.in_(ids))
    return UnlinkedPage(
        items=items[::-1], total=total, page=f.page, page_size=f.page_size, as_of=workspace_now(workspace)
    )


@router.post("/observations/{observation_id}/link")
async def link_observation(
    observation_id: uuid.UUID,
    body: LinkIn,
    session: DbSession,
    key: IdempotencyHeader,
    principal: Annotated[Principal, Depends(allow_change(Role.ADMIN, Role.SAP_CONSULTANT))],
) -> CommandOut:
    async def action() -> dict[str, Any]:
        workspace = await processing.lock_workspace(session, principal.workspace_id)
        observation = await session.scalar(
            select(Observation)
            .where(Observation.id == observation_id, Observation.workspace_id == workspace.id)
            .with_for_update()
        )
        if observation is None:
            raise NotFound("Meldung")
        if observation.version != body.expected_version or observation.link_state == LinkState.LINKED:
            raise Conflict("VERSION_CONFLICT", "Die Meldung wurde zwischenzeitlich zugeordnet.")
        process = await queries.find_process(session, Scope.of(principal), body.process_id)
        await processing.link_manually(
            session, workspace, observation, process, reason=body.reason, actor=principal.actor
        )
        return {"id": str(observation_id), "version": observation.version}

    return CommandOut.model_validate(
        await run_once(session, principal, key, f"link:{observation_id}", body, action)
    )


async def quarantine_items(session: AsyncSession, *where: Any) -> list[QuarantineOut]:
    rows = await session.execute(
        select(Quarantine, InboxEvent, Source.source_key)
        .join(InboxEvent, InboxEvent.id == Quarantine.inbox_id)
        .join(Source, Source.id == InboxEvent.source_id)
        .where(*where)
        .order_by(Quarantine.received_at.desc())
        .limit(100)
    )
    return [
        QuarantineOut(
            id=q.id,
            event_id=q.event_id,
            source=source,
            received_at=q.received_at,
            differences=[
                FieldDifference(field=name, first=inbox.payload.get(name), second=value)
                for name, value in q.payload.items()
                if inbox.payload.get(name) != value
            ],
        )
        for q, inbox, source in rows
    ]


@router.get("/quarantine")
async def quarantine(
    session: DbSession, principal: Annotated[Principal, Depends(allow(*TECHNICAL_READERS))]
) -> list[QuarantineOut]:
    return await quarantine_items(session, Quarantine.workspace_id == principal.workspace_id)
