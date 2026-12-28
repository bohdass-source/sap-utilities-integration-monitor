"""Server-side facts. Each one is derived from stored observations and names its evidence."""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import BERLIN
from app.domain.catalog import UNKNOWN_CAUSE, Rule, get_rule, rules_by_code
from app.domain.enums import DeadlineState
from app.domain.steps import step_label
from app.persistence.models import (
    Deadline,
    InboxEvent,
    Incident,
    IncidentAffected,
    Observation,
    Process,
    Quarantine,
    Source,
)


def local(value: datetime) -> str:
    return value.astimezone(BERLIN).strftime("%d.%m.%Y, %H:%M Uhr")


@dataclass
class CaseFacts:
    rule: Rule
    process_type: str | None
    facts: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    hypothesis: str | None = None
    next_steps: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    waiting_text: str = ""
    retry_text: str = ""


async def collect_facts(session: AsyncSession, incident: Incident) -> CaseFacts:
    rule = get_rule(incident.rule_code)
    process = await session.get(Process, incident.process_id) if incident.process_id else None
    case = CaseFacts(rule=rule, process_type=process.process_type if process else None)
    case.hypothesis, case.next_steps = rule.hypothesis_de, list(rule.next_steps_de)
    observations = (
        list(
            await session.scalars(
                select(Observation)
                .where(Observation.process_id == process.id)
                .order_by(Observation.occurred_at, Observation.event_id)
            )
        )
        if process
        else []
    )
    by_event = {o.event_id: o for o in observations}
    case.evidence_ids = [e for e in incident.evidence_ids if e in by_event]
    deadline = await _deadline(session, incident)
    case.waiting_text = _waiting_text(deadline)
    case.retry_text = _retry_text(rule, incident)

    if rule.trigger == "source":
        await _source_facts(session, incident, case)
    elif rule.code == "EVENT_CONFLICT":
        await _conflict_facts(session, incident, case)
    elif rule.trigger == "deadline":
        _deadline_facts(incident, deadline, case)
    elif rule.code == "MISSING_MALO_ID":
        _missing_malo_facts(incident, observations, case)
    else:
        _failure_facts(incident, by_event, case)
    if incident.recovered_at:
        case.facts.append(f"Die Wiederherstellung ist seit {local(incident.recovered_at)} belegt.")
    return case


def _missing_malo_facts(incident: Incident, observations: list[Observation], case: CaseFacts) -> None:
    reply_known = any(
        o.step == "MALO_IDENT_RESPONSE" and o.malo_id_present and o.event_id in case.evidence_ids
        for o in observations
    )
    if reply_known:
        case.facts = ["Die Antwort enthielt die MaLo-ID.", "In der Folgeanfrage fehlte die MaLo-ID."]
        case.hypothesis = "Die Feldzuordnung im Mapping könnte unvollständig sein."
        case.next_steps = [
            "Identifikation und Folgeanfrage vergleichen.",
            "Feldzuordnung prüfen und nach der Korrektur den Eingang kontrollieren.",
        ]
    else:
        case.facts = ["In der Folgeanfrage fehlte die MaLo-ID."]
        case.hypothesis = None
        case.missing = ["Antwort des Netzbetreibers mit der MaLo-ID"]


def _failure_facts(incident: Incident, by_event: dict[str, Observation], case: CaseFacts) -> None:
    case.facts = [case.rule.finding_de]
    last = by_event.get(incident.evidence_ids[-1]) if incident.evidence_ids else None
    if last is None:
        case.missing.append("Meldung des Quellsystems zum Fehler")
        return
    status = f", HTTP {last.http_status}" if last.http_status else ""
    case.facts.append(f"Betroffener Schritt: {step_label(last.step)}{status}.")
    if incident.source_retry_count:
        case.facts.append(f"Das Quellsystem hat den Schritt {incident.source_retry_count}-mal wiederholt.")
    if case.rule.code == UNKNOWN_CAUSE:
        if last.error_code is None:
            case.facts.append("Das Quellsystem hat keinen Fehlercode gemeldet.")
            case.missing.append("Fehlercode des Quellsystems")
        elif last.error_code in rules_by_code():
            case.facts.append(
                f"Gemeldeter Code: {last.error_code}. Er erklärt den Fehler in diesem Schritt nicht."
            )
        else:
            case.facts.append(
                f"Gemeldeter Code: {last.error_code}. Dieser Code ist im Katalog nicht beschrieben."
            )
            case.missing.append("Bedeutung des gemeldeten Fehlercodes")
        case.missing.append("Fehlerprotokoll des Quellsystems")


def _deadline_facts(incident: Incident, deadline: Deadline | None, case: CaseFacts) -> None:
    case.facts = [case.rule.finding_de]
    if deadline is None:
        case.missing.append("Beginn der Wartezeit")
        return
    if deadline.state == DeadlineState.MET and deadline.resolved_at:
        case.facts = [
            f"Die fachliche Antwort ist fristgerecht um {local(deadline.resolved_at)} entstanden. "
            "Sie hat den Monitor nur verspätet erreicht."
        ]
        case.hypothesis = None
        case.next_steps = ["Prüfen, warum die Meldung den Monitor verspätet erreicht hat."]
        return
    if deadline.state == DeadlineState.CANCELLED and deadline.breached_at is None:
        case.facts = ["Der Befund ist nach den aktuellen Meldungen nicht mehr belegt."]
        case.hypothesis = None
        case.next_steps = ["Verlauf des Vorgangs prüfen und die Störung als Fehlalarm bewerten."]
        return
    ended = deadline.state in (DeadlineState.CANCELLED, DeadlineState.MET_LATE)
    began = "begann um" if ended else "läuft seit"
    case.facts.append(f"Die Wartezeit {began} {local(deadline.started_at)}.")
    if deadline.breached_at:
        case.facts.append(f"Die interne Frist ist um {local(deadline.breached_at)} abgelaufen.")
    if deadline.state == DeadlineState.MET_LATE and deadline.resolved_at:
        case.facts[0] = "Die fachliche Antwort kam erst nach Ablauf der internen Frist."
        case.facts.append(f"Die Antwort ist um {local(deadline.resolved_at)} eingetroffen.")
        case.next_steps = [
            "Fristverletzung dokumentieren.",
            "Ursache der späten Antwort beim Partner klären.",
        ]
    elif deadline.state == DeadlineState.CANCELLED:
        case.facts[0] = "Auf diese Anfrage kam innerhalb der internen Frist keine fachliche Antwort."
        case.facts.append("Danach hat das Quellsystem eine neue Anfrage oder einen Fehler gemeldet.")
    elif incident.recovered_at is None:
        case.missing.append("Fachliche Antwort des Partners")


async def _source_facts(session: AsyncSession, incident: Incident, case: CaseFacts) -> None:
    source = await session.get_one(Source, incident.source_id)
    affected = await session.scalar(
        select(func.count()).select_from(IncidentAffected).where(IncidentAffected.incident_id == incident.id)
    )
    case.facts = [case.rule.finding_de]
    if source.last_http_status:
        case.facts.append(f"Letzter Lesezugriff auf {source.source_key}: HTTP {source.last_http_status}.")
    last = local(source.last_success_at) if source.last_success_at else "noch nie"
    case.facts.append(f"Letzter vollständiger Lesevorgang: {last}.")
    if incident.recovered_at:
        case.facts.append(f"Während der Störung waren {affected} Vorgänge nicht beobachtbar.")
        return
    case.facts.append(f"{affected} offene Vorgänge sind derzeit nicht beobachtbar.")
    case.missing.append("Protokolle der Quelle seit dem letzten vollständigen Lesevorgang")


async def _conflict_facts(session: AsyncSession, incident: Incident, case: CaseFacts) -> None:
    versions = await session.scalar(
        select(func.count())
        .select_from(Quarantine)
        .join(InboxEvent, InboxEvent.id == Quarantine.inbox_id)
        .where(Quarantine.event_id.in_(incident.evidence_ids), InboxEvent.source_id == incident.source_id)
    )
    case.facts = [case.rule.finding_de, f"Abweichende Fassungen in Quarantäne: {versions}."]


async def _deadline(session: AsyncSession, incident: Incident) -> Deadline | None:
    """The wait this incident is about, otherwise the latest one of the operation that still matters."""
    if incident.process_id is None:
        return None
    of_operation = select(Deadline).where(
        Deadline.process_id == incident.process_id,
        Deadline.operation_id == (incident.operation_id or ""),
    )
    newest = Deadline.started_at.desc()
    starts = [key.removeprefix("deadline:") for key in incident.occurrence_ids if key.startswith("deadline:")]
    if starts:
        # An incident can cover several waits. A proven violation outweighs a later wait that went well.
        proven = Deadline.breached_at.is_not(None).desc()
        return await session.scalar(
            of_operation.where(Deadline.start_event_id.in_(starts)).order_by(proven, newest).limit(1)
        )
    answered = func.coalesce(Deadline.reply_event_id == incident.recovery_event_id, False).desc()
    return await session.scalar(
        of_operation.where(Deadline.state != DeadlineState.CANCELLED).order_by(answered, newest).limit(1)
    )


def _retry_text(rule: Rule, incident: Incident) -> str:
    if not incident.source_retry_count:
        return rule.retry_text_de
    return (
        f"{rule.retry_text_de} Das Quellsystem hat die Anfrage bereits {incident.source_retry_count}-mal "
        "ohne Erfolg wiederholt. Der Monitor hat nichts gesendet."
    )


def _waiting_text(deadline: Deadline | None) -> str:
    if deadline is None or deadline.state == DeadlineState.CANCELLED:
        return "Für diesen Fall läuft keine Wartezeit auf eine fachliche Antwort."
    step = step_label(deadline.step)
    if deadline.resolved_at:
        return (
            f"Es fehlt keine Nachricht mehr. Die Antwort auf „{step}“ kam um {local(deadline.resolved_at)}."
        )
    return f"Es fehlt die Antwort auf „{step}“. Wir warten seit {local(deadline.started_at)}."
