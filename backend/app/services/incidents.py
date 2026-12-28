"""Incident episodes: aggregation, notifications and user decisions."""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.catalog import get_rule, load_catalog
from app.domain.enums import (
    ACTIVE_INCIDENT_STATUSES,
    BusinessStatus,
    DeadlineState,
    IncidentStatus,
    Priority,
    ResolutionKind,
    Role,
    Team,
)
from app.domain.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.domain.incident_states import TRANSITIONS
from app.domain.projection import Finding, Occurrence, ProcessView
from app.persistence.models import (
    Assignment,
    Incident,
    IncidentAffected,
    IncidentEvent,
    Membership,
    OutboxMessage,
    Process,
    Source,
    User,
    Workspace,
)
from app.reports.labels import INCIDENT_STATUS
from app.services import audit
from app.services.audit import SYSTEM, Actor

MIN_REASON = 10


def is_active(incident: Incident) -> bool:
    return incident.status in ACTIVE_INCIDENT_STATUSES


def add_event(
    session: AsyncSession,
    incident: Incident,
    kind: str,
    at: datetime,
    actor: Actor = SYSTEM,
    *,
    comment: str | None = None,
    evidence: str | None = None,
    from_status: str | None = None,
    to_status: str | None = None,
) -> None:
    session.add(
        IncidentEvent(
            workspace_id=incident.workspace_id,
            incident_id=incident.id,
            kind=kind,
            from_status=from_status,
            to_status=to_status,
            actor_id=actor.id,
            actor_label=actor.label,
            comment=comment,
            evidence_event_id=evidence,
            at=at,
        )
    )
    audit.publish(session, incident.workspace_id, "incident", incident.id)


async def _notify(session: AsyncSession, incident: Incident, kind: str, at: datetime) -> None:
    """At most one notification per episode, kind and recipient team."""
    title = f"{incident.incident_key}: {incident.title}"
    await session.execute(
        insert(OutboxMessage)
        .values(
            id=uuid.uuid4(),
            workspace_id=incident.workspace_id,
            dedupe_key=f"incident:{incident.id}:{kind}:{incident.owner_team}",
            payload={
                "incident_id": str(incident.id),
                "team": incident.owner_team,
                "kind": kind,
                "title": title,
            },
            created_at=at,
        )
        .on_conflict_do_nothing()
    )


async def _open_episode(
    session: AsyncSession,
    workspace: Workspace,
    *,
    aggregation_key: str,
    code: str,
    source_id: uuid.UUID,
    occurrences: Sequence[Occurrence],
    opened_at: datetime,
    previous: Incident | None = None,
    process: Process | None = None,
    finding: Finding | None = None,
) -> Incident:
    rule = get_rule(code)
    workspace.incident_seq += 1
    incident = Incident(
        id=uuid.uuid4(),
        workspace_id=workspace.id,
        incident_key=f"INC-{workspace.incident_seq:05d}",
        aggregation_key=aggregation_key,
        episode_no=previous.episode_no + 1 if previous else 1,
        previous_incident_id=previous.id if previous else None,
        process_id=process.id if process else None,
        source_id=source_id,
        interface_id=process.interface_id if process else None,
        operation_id=finding.operation_id if finding else None,
        step=finding.step if finding else None,
        rule_code=rule.code,
        rule_version=load_catalog().version,
        category=rule.category,
        priority=rule.priority,
        owner_team=rule.owner,
        status=IncidentStatus.OPEN,
        title=rule.title_de,
        occurrence_ids=[o.key for o in occurrences],
        evidence_ids=list(finding.evidence_ids) if finding else [],
        occurrence_count=len(occurrences),
        first_occurrence_at=occurrences[0].at,
        last_occurrence_at=occurrences[-1].at,
        opened_at=opened_at,
    )
    session.add(incident)
    await session.flush()
    add_event(session, incident, "OPENED", opened_at, to_status=IncidentStatus.OPEN)
    audit.record(
        session,
        workspace.id,
        SYSTEM,
        "incident.opened",
        "incident",
        incident.incident_key,
        opened_at,
        code=code,
        episode=incident.episode_no,
    )
    await _notify(session, incident, "PRIMARY", opened_at)
    return incident


async def reconcile_process(
    session: AsyncSession,
    workspace: Workspace,
    process: Process,
    view: ProcessView,
    incidents: list[Incident],
    now: datetime,
) -> None:
    """Bring the stored episodes in line with the findings of a fresh projection.

    Every occurrence belongs to exactly one episode. A new occurrence joins the active episode. After a
    decision it opens a linked one if it happened after the recovery the decision was based on, or after the
    decision itself if no recovery was observed. Anything older is a late report of the facts decided on.
    """
    replay = workspace.clock_mode == "demo"
    keys = [f"process:{process.process_key}:{f.operation_id}:{f.code}" for f in view.findings]
    current = set(keys)
    _hand_over(session, dict(zip(keys, view.findings, strict=True)), incidents, now)
    for key, finding in zip(keys, view.findings, strict=True):
        episodes = sorted((i for i in incidents if i.aggregation_key == key), key=lambda i: i.episode_no)
        if not episodes:
            episodes = [
                i for i in _under_other_operation(incidents, finding) if i.aggregation_key not in current
            ]
            for moved in episodes:
                moved.aggregation_key, moved.operation_id = key, finding.operation_id
                moved.version += 1
                comment = f"Schritt: {finding.operation_id}"
                add_event(session, moved, "OPERATION_ASSIGNED", now, comment=comment)
        # Also under another operation: a fact that was reported once is not reported a second time.
        known = {o for i in incidents if i.rule_code == finding.code for o in i.occurrence_ids}
        for occurrence in finding.occurrences:
            if occurrence.key in known:
                continue
            latest = episodes[-1] if episodes else None
            ended = None
            if latest and latest.ended_at and not is_active(latest):
                ended = min(latest.ended_at, latest.recovered_at or latest.ended_at)
            if latest is None or (ended is not None and occurrence.at > ended):
                latest = await _open_episode(
                    session,
                    workspace,
                    aggregation_key=key,
                    code=finding.code,
                    source_id=process.source_id,
                    occurrences=[occurrence],
                    opened_at=min(occurrence.at, now) if replay else now,
                    previous=latest,
                    process=process,
                    finding=finding,
                )
                episodes.append(latest)
                incidents.append(latest)
            else:
                latest.occurrence_ids = [*latest.occurrence_ids, occurrence.key]
                latest.occurrence_count += 1
                latest.first_occurrence_at = min(latest.first_occurrence_at, occurrence.at)
                latest.last_occurrence_at = max(latest.last_occurrence_at, occurrence.at)
        if episodes:
            await _refresh_episode(session, episodes[-1], finding, now, replay)

    for incident in incidents:
        orphaned = incident.aggregation_key.startswith("process:") and incident.aggregation_key not in current
        if orphaned and is_active(incident) and incident.recovered_at is None:
            incident.recovered_at = now
            incident.recovery_note = _revision_note(incident, view)
            incident.version += 1
            add_event(session, incident, "FINDING_REVISED", now, comment=incident.recovery_note)
            audit.record(
                session,
                workspace.id,
                SYSTEM,
                "incident.finding_revised",
                "incident",
                incident.incident_key,
                now,
            )


def _hand_over(
    session: AsyncSession, findings: Mapping[str, Finding], incidents: Sequence[Incident], now: datetime
) -> None:
    """Release occurrences that turned out to belong to another operation, which reports them itself.

    Otherwise the recovery of the first operation would hide that the other one is still open. What a person
    has decided on stays as it is.
    """
    for incident in incidents:
        finding = findings.get(incident.aggregation_key)
        if finding is None or not is_active(incident):
            continue
        elsewhere = {
            occurrence.key: key
            for key, other in findings.items()
            if other.code == finding.code and key != incident.aggregation_key
            for occurrence in other.occurrences
        }
        own = {occurrence.key for occurrence in finding.occurrences}
        moved = [key for key in incident.occurrence_ids if key not in own and key in elsewhere]
        reported = {
            o
            for i in incidents
            if i is not incident and i.rule_code == finding.code
            for o in i.occurrence_ids
        }
        if len(moved) == len(incident.occurrence_ids) and own <= reported:
            # Nothing would be left of it, so the whole incident follows its occurrences.
            target = elsewhere[moved[-1]]
            if not _assign_operation(session, incident, target, findings[target], incidents, now):
                continue
            finding = findings[target]
            moved = [key for key in moved if elsewhere[key] != target]
        if not moved:
            continue
        incident.occurrence_ids = [key for key in incident.occurrence_ids if key not in moved]
        incident.occurrence_count = len(incident.occurrence_ids)
        # Without a remaining one the incident gets the occurrences of its own finding right after this.
        times = [o.at for o in finding.occurrences if o.key in incident.occurrence_ids]
        times = times or [o.at for o in finding.occurrences if o.key not in reported]
        if times:
            incident.first_occurrence_at, incident.last_occurrence_at = min(times), max(times)
        incident.version += 1
        steps = sorted({findings[elsewhere[key]].operation_id for key in moved})
        comment = f"{len(moved)} Vorkommen gehören zu Schritt: {', '.join(steps)}"
        add_event(session, incident, "OCCURRENCES_MOVED", now, comment=comment)


def _assign_operation(
    session: AsyncSession,
    incident: Incident,
    key: str,
    finding: Finding,
    incidents: Sequence[Incident],
    now: datetime,
) -> bool:
    """Make it the next episode of the other operation, unless that one has an active incident already."""
    episodes = [i for i in incidents if i.aggregation_key == key]
    if any(is_active(i) for i in episodes):
        return False
    previous = max(episodes, key=lambda i: i.episode_no, default=None)
    incident.aggregation_key, incident.operation_id = key, finding.operation_id
    incident.episode_no = previous.episode_no + 1 if previous else 1
    incident.previous_incident_id = previous.id if previous else None
    incident.version += 1
    add_event(session, incident, "OPERATION_ASSIGNED", now, comment=f"Schritt: {finding.operation_id}")
    return True


def _under_other_operation(incidents: Sequence[Incident], finding: Finding) -> list[Incident]:
    """All episodes with the same occurrences, reported before their operation was known, oldest first."""
    keys = {occurrence.key for occurrence in finding.occurrences}
    source = next(
        (i.aggregation_key for i in incidents if i.rule_code == finding.code and keys & {*i.occurrence_ids}),
        None,
    )
    return sorted((i for i in incidents if i.aggregation_key == source), key=lambda i: i.episode_no)


def _revision_note(incident: Incident, view: ProcessView) -> str:
    in_time = {f"deadline:{d.start_event_id}" for d in view.deadlines if d.state is DeadlineState.MET}
    if in_time.intersection(incident.occurrence_ids):
        return "Neu bewertet: Eine verspätet eingegangene Meldung widerlegt den Befund."
    return "Neu bewertet: Der Befund ist nach den aktuellen Meldungen nicht mehr belegt."


async def _refresh_episode(
    session: AsyncSession, incident: Incident, finding: Finding, now: datetime, replay: bool
) -> None:
    before = (incident.occurrence_count, incident.recovered_at, incident.correction_event_id)
    if is_active(incident):
        incident.evidence_ids = list(finding.evidence_ids)
        incident.source_retry_count = finding.source_retry_count
    if finding.correction_event_id and incident.correction_event_id != finding.correction_event_id:
        incident.correction_event_id = finding.correction_event_id
        add_event(session, incident, "CORRECTION_OBSERVED", now, evidence=finding.correction_event_id)
    recovered = finding.recovered_at
    if recovered and incident.recovered_at is None:
        incident.recovered_at = recovered
        incident.recovery_event_id = finding.recovery_event_id
        at = recovered if replay else now
        add_event(session, incident, "RECOVERY_OBSERVED", at, evidence=finding.recovery_event_id)
    elif recovered is None and incident.recovered_at is not None and is_active(incident):
        incident.recovered_at = incident.recovery_event_id = incident.recovery_note = None
        add_event(session, incident, "RECOVERY_LOST", now)
    if finding.escalated and not incident.escalated and is_active(incident):
        incident.escalated = True
        if incident.priority in (Priority.MEDIUM, Priority.LOW):
            incident.priority = Priority.HIGH
        add_event(session, incident, "ESCALATED", now, comment="Interne Eskalationsschwelle überschritten.")
        await _notify(session, incident, "ESCALATION", now)
    if before != (incident.occurrence_count, incident.recovered_at, incident.correction_event_id):
        incident.version += 1


async def raise_conflict(
    session: AsyncSession,
    workspace: Workspace,
    *,
    source_id: uuid.UUID,
    event_id: str,
    process: Process | None,
    occurrence: Occurrence,
    now: datetime,
) -> None:
    key = f"conflict:{source_id}:{event_id}"
    latest = await _latest_episode(session, workspace.id, key)
    if latest and occurrence.key in latest.occurrence_ids:
        return
    if latest and is_active(latest):
        latest.occurrence_ids = [*latest.occurrence_ids, occurrence.key]
        latest.occurrence_count += 1
        latest.version += 1
        audit.publish(session, workspace.id, "incident", latest.id)
        return
    opened = min(occurrence.at, now) if workspace.clock_mode == "demo" else now
    incident = await _open_episode(
        session,
        workspace,
        aggregation_key=key,
        code="EVENT_CONFLICT",
        source_id=source_id,
        occurrences=[occurrence],
        opened_at=opened,
        previous=latest,
        process=process,
    )
    incident.evidence_ids = [event_id]


async def report_source_outage(
    session: AsyncSession, workspace: Workspace, source: Source, code: str, run_id: uuid.UUID, now: datetime
) -> None:
    """One incident per source and outage period, with the list of processes that are no longer observable."""
    key = f"source:{source.source_key}:{code}"
    occurrence = Occurrence(f"collect:{run_id}", now)
    incident = await _latest_episode(session, workspace.id, key)
    if incident is None or not is_active(incident) or incident.recovered_at is not None:
        if incident is not None and is_active(incident):
            incident.recovered_at = None
            incident.version += 1
            add_event(session, incident, "RECOVERY_LOST", now)
        else:
            incident = await _open_episode(
                session,
                workspace,
                aggregation_key=key,
                code=code,
                source_id=source.id,
                occurrences=[occurrence],
                opened_at=now,
                previous=incident,
            )
    if occurrence.key not in incident.occurrence_ids:
        incident.occurrence_ids = [*incident.occurrence_ids[-99:], occurrence.key]
        incident.occurrence_count += 1
        incident.last_occurrence_at = now
        # One more failed read changes nothing a decision depends on, so the version stays. Otherwise every
        # poll during an outage would refuse the commands of the people who handle it.
        audit.publish(session, workspace.id, "incident", incident.id)
    await refresh_affected(session, incident, source)


async def refresh_affected(session: AsyncSession, incident: Incident, source: Source) -> None:
    affected = list(
        await session.scalars(
            select(Process.id).where(
                Process.workspace_id == source.workspace_id,
                Process.observed_by.contains([source.id]),
                Process.business_status.not_in(
                    (BusinessStatus.COMPLETED, BusinessStatus.REJECTED, BusinessStatus.BLOCKED)
                ),
            )
        )
    )
    if affected:
        await session.execute(
            insert(IncidentAffected)
            .values([{"incident_id": incident.id, "process_id": pid} for pid in affected])
            .on_conflict_do_nothing()
        )


async def active_source_incidents(session: AsyncSession, source: Source) -> list[Incident]:
    return list(
        await session.scalars(
            select(Incident).where(
                Incident.source_id == source.id,
                Incident.aggregation_key.startswith("source:"),
                Incident.status.in_(ACTIVE_INCIDENT_STATUSES),
            )
        )
    )


async def mark_source_recovered(session: AsyncSession, source: Source, now: datetime) -> None:
    for incident in await active_source_incidents(session, source):
        if incident.recovered_at is None:
            incident.recovered_at = now
            incident.version += 1
            add_event(session, incident, "RECOVERY_OBSERVED", now, comment="Die Quelle wird wieder gelesen.")


async def _latest_episode(session: AsyncSession, workspace_id: uuid.UUID, key: str) -> Incident | None:
    return await session.scalar(
        select(Incident)
        .where(Incident.workspace_id == workspace_id, Incident.aggregation_key == key)
        .order_by(Incident.episode_no.desc())
        .limit(1)
        .with_for_update()
    )


# --- user decisions -------------------------------------------------------------------------------


async def lock_for_update(
    session: AsyncSession, workspace_id: uuid.UUID, incident_id: uuid.UUID, expected_version: int
) -> Incident:
    incident = await session.scalar(
        select(Incident)
        .where(Incident.id == incident_id, Incident.workspace_id == workspace_id)
        .with_for_update()
    )
    if incident is None:
        raise NotFound("Störung")
    if incident.version != expected_version:
        raise Conflict(
            "VERSION_CONFLICT",
            "Die Störung wurde zwischenzeitlich geändert. Bitte laden Sie die Seite neu.",
            details={"current_version": incident.version},
        )
    return incident


async def assign(
    session: AsyncSession,
    incident: Incident,
    *,
    team: Team,
    assignee_id: uuid.UUID | None,
    actor: Actor,
    now: datetime,
) -> None:
    if incident.status == IncidentStatus.CLOSED:
        raise Conflict("INCIDENT_CLOSED", "Eine geschlossene Störung kann nicht zugewiesen werden.")
    label = None
    if assignee_id is not None:
        person = await session.execute(
            select(User.display_name, Membership.role, Membership.team)
            .join(Membership, Membership.user_id == User.id)
            .where(
                User.id == assignee_id,
                Membership.is_active,
                Membership.role != Role.AUDITOR,
                Membership.workspace_id == incident.workspace_id,
            )
        )
        found = person.first()
        if found is None:
            raise Unprocessable("UNKNOWN_ASSIGNEE", "Die ausgewählte Person ist nicht verfügbar.")
        label, role, own_team = found
        if role == Role.FACHBEREICH and own_team != team:
            raise Unprocessable(
                "ASSIGNEE_OUTSIDE_TEAM",
                "Diese Person sieht nur Störungen ihres eigenen Teams. Bitte wählen Sie dieses Team.",
            )
    before = {"team": incident.owner_team, "assignee_id": str(incident.assignee_id or "")}
    incident.owner_team = team
    incident.assignee_id = assignee_id
    incident.first_assigned_at = incident.first_assigned_at or now
    incident.version += 1
    session.add(
        Assignment(
            workspace_id=incident.workspace_id,
            incident_id=incident.id,
            team=team,
            assignee_id=assignee_id,
            assigned_by=actor.id,
            at=now,
        )
    )
    target = f"{team}, {label}" if label else str(team)
    add_event(session, incident, "ASSIGNED", now, actor, comment=f"Zugewiesen an {target}")
    audit.record(
        session,
        incident.workspace_id,
        actor,
        "incident.assigned",
        "incident",
        incident.incident_key,
        now,
        before=before,
        after={"team": team, "assignee_id": str(assignee_id or "")},
    )


async def transition(
    session: AsyncSession,
    incident: Incident,
    *,
    target: IncidentStatus,
    role: Role,
    actor: Actor,
    now: datetime,
    reason: str | None,
    kind: ResolutionKind | None = None,
) -> None:
    current = IncidentStatus(incident.status)
    allowed = TRANSITIONS.get((current, target))
    if allowed is None:
        raise Conflict(
            "INVALID_TRANSITION",
            "Die Störung hat diesen Status bereits."
            if current is target
            else f"Der Wechsel von „{INCIDENT_STATUS[current]}“ nach „{INCIDENT_STATUS[target]}“ "
            "ist nicht möglich.",
        )
    if role not in allowed:
        raise Forbidden()
    reason = (reason or "").strip() or None
    needs_reason = target in (IncidentStatus.RESOLVED, IncidentStatus.CLOSED) or (
        current is IncidentStatus.RESOLVED and target is IncidentStatus.IN_PROGRESS
    )
    if needs_reason and len(reason or "") < MIN_REASON:
        raise Unprocessable(
            "REASON_REQUIRED", f"Bitte begründen Sie die Entscheidung mit mindestens {MIN_REASON} Zeichen."
        )
    if target is IncidentStatus.CLOSED:
        kind = _check_closing(incident, current, kind)
        incident.resolution_kind = kind
        incident.ended_at = incident.ended_at or now
    if target is IncidentStatus.RESOLVED:
        incident.first_resolved_at = incident.first_resolved_at or now
        incident.ended_at = now
        incident.resolution_text = reason
    if target is IncidentStatus.IN_PROGRESS and current is IncidentStatus.RESOLVED:
        await _ensure_no_newer_episode(session, incident)
        incident.ended_at = None
    incident.status = target
    incident.version += 1
    if incident.resolution_text is None and target is IncidentStatus.CLOSED:
        incident.resolution_text = reason
    add_event(
        session, incident, "STATUS_CHANGED", now, actor, comment=reason, from_status=current, to_status=target
    )
    audit.record(
        session,
        incident.workspace_id,
        actor,
        "incident.transitioned",
        "incident",
        incident.incident_key,
        now,
        before={"status": current},
        after={"status": target, "kind": kind},
    )


def _check_closing(
    incident: Incident, current: IncidentStatus, kind: ResolutionKind | None
) -> ResolutionKind:
    if current is not IncidentStatus.RESOLVED:
        if kind is not ResolutionKind.FALSE_ALARM:
            raise Conflict(
                "RESOLUTION_MISSING",
                "Ohne dokumentierte Lösung ist nur der Abschluss als Fehlalarm möglich.",
            )
        return kind
    kind = kind or ResolutionKind.FIXED
    if kind is ResolutionKind.FIXED and incident.recovered_at is None:
        raise Conflict(
            "RECOVERY_NOT_OBSERVED",
            "Die Wiederherstellung ist noch nicht belegt. Ein technischer Erfolg allein genügt nicht.",
        )
    return kind


async def _ensure_no_newer_episode(session: AsyncSession, incident: Incident) -> None:
    latest = await _latest_episode(session, incident.workspace_id, incident.aggregation_key)
    if latest is not None and latest.id != incident.id:
        raise Conflict("NEWER_EPISODE", "Zu dieser Störung gibt es bereits eine neuere Episode.")


async def comment(
    session: AsyncSession,
    incident: Incident,
    *,
    text: str,
    business_confirmation: bool,
    actor: Actor,
    now: datetime,
) -> None:
    if business_confirmation and incident.status == IncidentStatus.CLOSED:
        raise Conflict("INCIDENT_CLOSED", "Die Störung ist bereits abgeschlossen.")
    kind = "BUSINESS_CONFIRMED" if business_confirmation else "COMMENT"
    incident.version += 1
    add_event(session, incident, kind, now, actor, comment=text)
    audit.record(
        session,
        incident.workspace_id,
        actor,
        "incident.business_confirmed" if business_confirmation else "incident.commented",
        "incident",
        incident.incident_key,
        now,
    )
