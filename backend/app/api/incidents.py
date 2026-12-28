import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import embeddings
from app.ai.explain import QUESTIONS_DE, anonymize, explain, questions_for
from app.ai.facts import collect_facts
from app.ai.providers import ProviderError, build_provider
from app.ai.retrieval import search_runbooks, valid_runbook
from app.api import views
from app.api.commands import IdempotencyHeader, limiter, run_once
from app.api.db import DbSession
from app.api.monitoring import quarantine_items
from app.api.schemas import (
    AssignIn,
    AssistantStatus,
    CommandOut,
    CommentIn,
    ExplainIn,
    ExplainOut,
    IncidentDetail,
    IncidentEventOut,
    IncidentPage,
    NotificationOut,
    NotificationPage,
    PersonRef,
    Ref,
    RunbookOut,
    RunbookRef,
    SearchOut,
    TransitionIn,
)
from app.auth.principal import CurrentPrincipal, Principal, allow_change
from app.core.clock import workspace_now
from app.core.config import get_settings
from app.domain.enums import IncidentStatus, Role
from app.domain.errors import Forbidden, NotFound
from app.domain.incident_states import allowed_targets
from app.persistence.models import (
    InboxEvent,
    Incident,
    IncidentAffected,
    IncidentEvent,
    Membership,
    Notification,
    Process,
    Quarantine,
    User,
    Workspace,
)
from app.services import incidents as service
from app.services import queries
from app.services.processing import lock_workspace
from app.services.queries import Filters, ListQuery, Scope

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Störungen"])
WORKERS = (Role.ADMIN, Role.SAP_CONSULTANT, Role.IT_SUPPORT)


@router.get("/incidents")
async def list_incidents(f: ListQuery, session: DbSession, principal: CurrentPrincipal) -> IncidentPage:
    workspace = await session.get_one(Workspace, principal.workspace_id)
    rows, total = await queries.page(
        session,
        queries.incidents(f, Scope.of(principal), *views.INCIDENT_COLUMNS),
        f,
        {
            "opened_at": Incident.opened_at,
            "last_occurrence_at": Incident.last_occurrence_at,
            # Descending priority means most urgent first.
            "priority": -queries.priority_rank,
            "status": Incident.status,
        },
        "priority",
        Incident.id,
    )
    return IncidentPage(
        items=[views.incident_item(row) for row in rows],
        total=total,
        page=f.page,
        page_size=f.page_size,
        as_of=workspace_now(workspace),
    )


@router.get("/incidents/{incident_id}")
async def get_incident(incident_id: str, session: DbSession, principal: CurrentPrincipal) -> IncidentDetail:
    scope = Scope.of(principal)
    incident = await queries.find_incident(session, scope, incident_id)
    row = (
        await session.execute(
            queries.incidents(Filters(), scope, *views.INCIDENT_COLUMNS).where(Incident.id == incident.id)
        )
    ).one()
    case = await collect_facts(session, incident)
    workspace = await session.get_one(Workspace, incident.workspace_id)
    runbook = await valid_runbook(session, case.rule.runbook_id, workspace_now(workspace))
    episodes = await session.execute(
        select(Incident.incident_key, Incident.status)
        .where(
            scope.incidents(),
            Incident.aggregation_key == incident.aggregation_key,
            Incident.id != incident.id,
        )
        .order_by(Incident.episode_no)
    )
    affected = await session.execute(
        select(Process.process_key, Process.business_status)
        .join(IncidentAffected, IncidentAffected.process_id == Process.id)
        .where(IncidentAffected.incident_id == incident.id)
        .order_by(Process.process_key)
    )
    events = await session.scalars(
        select(IncidentEvent).where(IncidentEvent.incident_id == incident.id).order_by(IncidentEvent.seq)
    )
    worker = principal.role in WORKERS
    closed = incident.status == IncidentStatus.CLOSED
    malo_card = incident.rule_code == "MISSING_MALO_ID" and case.hypothesis is not None
    return IncidentDetail(
        incident=views.incident_item(row),
        rule_version=incident.rule_version,
        finding_de=(
            "Die MaLo-ID lag in der Antwort vor, fehlt aber in der Folgeanfrage."
            if malo_card
            else case.facts[0]  # may state that a late message changed the finding
        ),
        hypothesis_de=case.rule.hypothesis_de if case.hypothesis else None,
        actions_de=case.rule.next_steps_de if malo_card else case.next_steps,
        retry_text_de=case.rule.retry_text_de,
        evidence_ids=incident.evidence_ids,
        occurrence_ids=incident.occurrence_ids,
        correction_event_id=incident.correction_event_id,
        recovery_event_id=incident.recovery_event_id,
        recovery_note=incident.recovery_note,
        resolution_kind=incident.resolution_kind,
        resolution_text=incident.resolution_text,
        first_assigned_at=incident.first_assigned_at,
        first_resolved_at=incident.first_resolved_at,
        ended_at=incident.ended_at,
        runbook=RunbookRef(code=runbook.code, version=runbook.version, title=runbook.title)
        if runbook
        else None,
        episodes=[Ref(key=k, name=s) for k, s in episodes],
        affected=[Ref(key=k, name=s) for k, s in affected],
        events=[
            IncidentEventOut(
                kind=e.kind,
                from_status=e.from_status,
                to_status=e.to_status,
                actor=e.actor_label,
                comment=e.comment,
                evidence_event_id=e.evidence_event_id,
                at=e.at,
            )
            for e in events
        ],
        notifications=await _notifications(session, Notification.incident_id == incident.id),
        allowed_transitions=allowed_targets(IncidentStatus(incident.status), principal.role),
        can_assign=worker and not closed,
        can_comment=principal.role is not Role.AUDITOR,
        can_confirm_business=principal.role is Role.FACHBEREICH and not closed,
        can_explain=principal.role is not Role.AUDITOR,
        questions=questions_for(case.process_type),
        assignees=await _assignees(session, incident.workspace_id) if worker else [],
        quarantine=await quarantine_items(
            session,
            Quarantine.workspace_id == incident.workspace_id,
            Quarantine.event_id.in_(incident.evidence_ids),
            InboxEvent.source_id == incident.source_id,
        )
        if incident.rule_code == "EVENT_CONFLICT"
        else [],
    )


async def _assignees(session: AsyncSession, workspace_id: uuid.UUID) -> list[PersonRef]:
    rows = await session.execute(
        select(User.id, User.display_name, Membership.role, Membership.team)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == workspace_id, Membership.is_active, Membership.role != Role.AUDITOR)
        .order_by(User.display_name)
    )
    return [PersonRef(id=i, name=n, role=r, team=t) for i, n, r, t in rows]


async def _notifications(session: AsyncSession, *where: Any, limit: int = 50, offset: int = 0) -> list[Any]:
    rows = await session.execute(
        select(Notification, Incident.incident_key)
        .join(Incident, Incident.id == Notification.incident_id)
        .where(*where)
        .order_by(Notification.created_at.desc(), Notification.id)
        .limit(limit)
        .offset(offset)
    )
    return [
        NotificationOut(
            id=n.id,
            incident_key=key,
            recipient_team=n.recipient_team,
            kind=n.kind,
            title=n.title,
            created_at=n.created_at,
        )
        for n, key in rows
    ]


@router.get("/notifications")
async def notifications(f: ListQuery, session: DbSession, principal: CurrentPrincipal) -> NotificationPage:
    scope = Scope.of(principal)
    workspace = await session.get_one(Workspace, principal.workspace_id)
    where = [scope.incidents()]
    if scope.team:
        where.append(Notification.recipient_team == scope.team)
    total = await queries.count(
        session,
        select(Notification.id).join(Incident, Incident.id == Notification.incident_id).where(*where),
    )
    return NotificationPage(
        items=await _notifications(session, *where, limit=f.page_size, offset=(f.page - 1) * f.page_size),
        total=total,
        page=f.page,
        page_size=f.page_size,
        as_of=workspace_now(workspace),
    )


# --- commands -------------------------------------------------------------------------------------


async def _locked(
    session: AsyncSession, principal: Principal, reference: str, expected_version: int
) -> tuple[Incident, Workspace]:
    visible_id = (await queries.find_incident(session, Scope.of(principal), reference)).id
    # The row may have changed since the check, so the locked version is read afresh.
    session.expire_all()
    # Same order of locks as the worker, otherwise the two could block each other.
    workspace = await lock_workspace(session, principal.workspace_id)
    incident = await service.lock_for_update(session, workspace.id, visible_id, expected_version)
    return incident, workspace


@router.post("/incidents/{incident_id}/assign")
async def assign(
    incident_id: str,
    body: AssignIn,
    session: DbSession,
    key: IdempotencyHeader,
    principal: Annotated[Principal, Depends(allow_change(*WORKERS))],
) -> CommandOut:
    async def action() -> dict[str, Any]:
        incident, workspace = await _locked(session, principal, incident_id, body.expected_version)
        await service.assign(
            session,
            incident,
            team=body.team,
            assignee_id=body.assignee_id,
            actor=principal.actor,
            now=workspace_now(workspace),
        )
        return {"id": incident.incident_key, "version": incident.version}

    return CommandOut.model_validate(
        await run_once(session, principal, key, f"assign:{incident_id}", body, action)
    )


@router.post("/incidents/{incident_id}/transition")
async def transition(
    incident_id: str,
    body: TransitionIn,
    session: DbSession,
    key: IdempotencyHeader,
    principal: Annotated[Principal, Depends(allow_change(*WORKERS))],
) -> CommandOut:
    async def action() -> dict[str, Any]:
        incident, workspace = await _locked(session, principal, incident_id, body.expected_version)
        await service.transition(
            session,
            incident,
            target=body.target,
            role=principal.role,
            actor=principal.actor,
            now=workspace_now(workspace),
            reason=body.reason,
            kind=body.resolution_kind,
        )
        return {"id": incident.incident_key, "version": incident.version}

    return CommandOut.model_validate(
        await run_once(session, principal, key, f"transition:{incident_id}", body, action)
    )


@router.post("/incidents/{incident_id}/comments")
async def comment(
    incident_id: str,
    body: CommentIn,
    session: DbSession,
    key: IdempotencyHeader,
    principal: Annotated[Principal, Depends(allow_change(*WORKERS, Role.FACHBEREICH))],
) -> CommandOut:
    if body.business_confirmation and principal.role is not Role.FACHBEREICH:
        raise Forbidden("Das fachliche Ergebnis bestätigt der zuständige Fachbereich.")

    async def action() -> dict[str, Any]:
        incident, workspace = await _locked(session, principal, incident_id, body.expected_version)
        await service.comment(
            session,
            incident,
            text=body.text,
            business_confirmation=body.business_confirmation,
            actor=principal.actor,
            now=workspace_now(workspace),
        )
        return {"id": incident.incident_key, "version": incident.version}

    return CommandOut.model_validate(
        await run_once(session, principal, key, f"comment:{incident_id}", body, action)
    )


# --- assistant ------------------------------------------------------------------------------------


@router.post("/incidents/{incident_id}/explain")
async def explain_incident(
    incident_id: str,
    body: ExplainIn,
    session: DbSession,
    key: IdempotencyHeader,
    principal: Annotated[Principal, Depends(allow_change(*WORKERS, Role.FACHBEREICH))],
) -> ExplainOut:
    limiter.check(f"explain:{principal.user_id}", get_settings().explain_rate_per_minute)

    async def action() -> dict[str, Any]:
        incident = await queries.find_incident(session, Scope.of(principal), incident_id)
        workspace = await session.get_one(Workspace, principal.workspace_id)
        return await explain(
            session,
            incident,
            scope=Scope.of(principal),
            question=body.question,
            use_model=body.use_model,
            user_id=principal.user_id,
            now=workspace_now(workspace),
        )

    return ExplainOut.model_validate(
        await run_once(
            session, principal, key, f"explain:{incident_id}", body, action, changes_demo_state=False
        )
    )


@router.get("/assistant")
async def assistant(principal: CurrentPrincipal) -> AssistantStatus:
    provider = build_provider()
    return AssistantStatus(
        questions=list(QUESTIONS_DE),
        provider=provider.name if provider else "rules",
        model_available=provider is not None,
        external=provider is not None and provider.name == "openai",
        semantic_search=embeddings.is_enabled(),
    )


@router.get("/runbooks/search")
async def search(q: str, session: DbSession, principal: CurrentPrincipal) -> SearchOut:
    workspace = await session.get_one(Workspace, principal.workspace_id)
    vector = None
    if embeddings.is_enabled():
        try:
            vector = (await embeddings.embed([anonymize(q[:300])]))[0]
        except ProviderError:
            logger.warning("search.semantic_unavailable")  # full-text search answers alone
    hits = await search_runbooks(session, q[:300], as_of=workspace_now(workspace), limit=10, vector=vector)
    mode = "fulltext" if vector is None else "hybrid"
    return SearchOut.model_validate({"mode": mode, "hits": [hit.__dict__ for hit in hits]})


@router.get("/runbooks/{code}")
async def runbook(code: str, session: DbSession, principal: CurrentPrincipal) -> RunbookOut:
    now = workspace_now(await session.get_one(Workspace, principal.workspace_id))
    row = await valid_runbook(session, code, now)
    if row is None:
        raise NotFound("Anleitung")
    return RunbookOut.model_validate(row, from_attributes=True)
