"""Filters, visibility and figures. Lists, cards, reports and exports all use the functions below, so a
number on a card always equals the total of the list behind it."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Any, Literal

from fastapi import Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ColumnElement, Select, and_, case, exists, func, or_, select, true, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.auth.principal import Principal
from app.core.clock import BERLIN
from app.domain.enums import (
    ACTIVE_INCIDENT_STATUSES,
    BusinessStatus,
    DeadlineState,
    IncidentStatus,
    MarketRole,
    Priority,
    ProcessType,
    Role,
    Team,
)
from app.domain.errors import NotFound, Unprocessable
from app.domain.events import BusinessTime
from app.persistence.models import (
    Deadline,
    InboxEvent,
    Incident,
    IncidentAffected,
    Interface,
    Message,
    Observation,
    Partner,
    Process,
    Source,
)

Sender = aliased(Partner)
Receiver = aliased(Partner)
ACTIVE = "ACTIVE"


# Column lists differ per caller, so the row shape is not tracked statically.
type Rows = Select[*tuple[Any, ...]]


# Control characters cannot be stored or written to a spreadsheet.
FilterText = Annotated[str, Field(pattern=r"^[^\x00-\x1f\x7f]*$")]


class Filters(BaseModel):
    """Common filter. Time bounds are half-open: ``from`` inclusive, ``to`` exclusive."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: BusinessTime | None = Field(default=None, alias="from")
    to: BusinessTime | None = None
    source: FilterText | None = Field(default=None, max_length=120)
    interface: FilterText | None = Field(default=None, max_length=120)
    team: Team | None = None
    process_type: ProcessType | None = None
    partner: FilterText | None = Field(default=None, max_length=120)
    sender: MarketRole | None = None
    receiver: MarketRole | None = None
    status: FilterText | None = Field(default=None, max_length=40)
    priority: Priority | None = None
    code: FilterText | None = Field(default=None, max_length=60)
    q: FilterText | None = Field(default=None, max_length=120)


class ListFilters(Filters):
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=25, ge=1, le=100)
    sort: str | None = Field(default=None, max_length=40)
    direction: Literal["asc", "desc"] = "desc"


FilterQuery = Annotated[Filters, Query()]
ListQuery = Annotated[ListFilters, Query()]


@dataclass(frozen=True)
class Scope:
    """What a principal may see. Every query of the API starts from one of these conditions."""

    workspace_id: uuid.UUID
    team: str | None = None  # set only for the restricted business role

    @classmethod
    def of(cls, principal: Principal) -> "Scope":
        restricted = principal.role is Role.FACHBEREICH
        return cls(principal.workspace_id, principal.team or "-" if restricted else None)

    def processes(self, column: Any = Process.id) -> ColumnElement[bool]:
        if self.team is None:
            return true()
        return or_(
            exists().where(
                Incident.process_id == column,
                Incident.owner_team == self.team,
                Incident.workspace_id == self.workspace_id,
            ),
            exists().where(
                IncidentAffected.process_id == column,
                IncidentAffected.incident_id == Incident.id,
                Incident.owner_team == self.team,
                Incident.workspace_id == self.workspace_id,
            ),
        )

    def incidents(self) -> ColumnElement[bool]:
        mine = Incident.workspace_id == self.workspace_id
        return mine if self.team is None else and_(mine, Incident.owner_team == self.team)


def _between(column: Any, f: Filters) -> list[ColumnElement[bool]]:
    conditions = []
    if f.from_:
        conditions.append(column >= f.from_)
    if f.to:
        conditions.append(column < f.to)
    return conditions


def belongs(process_id: Any, incident_ids: Any) -> ColumnElement[bool]:
    """The process of an incident, or one that a source outage affects."""
    return or_(
        process_id.in_(select(Incident.process_id).where(Incident.id.in_(incident_ids))),
        process_id.in_(
            select(IncidentAffected.process_id).where(IncidentAffected.incident_id.in_(incident_ids))
        ),
    )


def _team_incidents(team: str, scope: Scope) -> Any:
    return select(Incident.id).where(scope.incidents(), Incident.owner_team == team)


def _process_conditions(f: Filters, scope: Scope) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = [Process.workspace_id == scope.workspace_id, scope.processes()]
    if f.source:
        where.append(Source.source_key == f.source)
    if f.interface:
        where.append(Interface.interface_key == f.interface)
    if f.process_type:
        where.append(Process.process_type == f.process_type)
    if f.partner:
        where.append(or_(Sender.partner_key == f.partner, Receiver.partner_key == f.partner))
    if f.team:
        where.append(belongs(Process.id, _team_incidents(f.team, scope)))
    # Direction of the opening request, taken from the interface definition.
    if f.sender:
        where.append(Interface.sender_role == f.sender)
    if f.receiver:
        where.append(Interface.receiver_role == f.receiver)
    return where


def _join_process(statement: Rows) -> Rows:
    return (
        statement.join(Source, Source.id == Process.source_id)
        .outerjoin(Interface, Interface.id == Process.interface_id)
        .outerjoin(Sender, Sender.id == Process.sender_partner_id)
        .outerjoin(Receiver, Receiver.id == Process.receiver_partner_id)
    )


def _with_incident(f: Filters, scope: Scope) -> list[ColumnElement[bool]]:
    """Processes and messages have no code or priority. The filter means the incidents behind them."""
    if not (f.priority or f.code):
        return []
    wanted = f.model_copy(update={"status": None, "q": None})
    return [belongs(Process.id, incidents(wanted, scope, Incident.id))]


def processes(f: Filters, scope: Scope, *columns: Any) -> Rows:
    where = _process_conditions(f, scope) + _between(Process.started_at, f) + _with_incident(f, scope)
    if f.status:
        where.append(Process.business_status == f.status)
    if f.q:
        reference = exists().where(
            Observation.process_id == Process.id,
            or_(
                Observation.event_id == f.q,
                Observation.message_id == f.q,
                Observation.operation_id == f.q,
                Observation.correlation_id == f.q,
            ),
        )
        where.append(or_(func.upper(Process.process_key) == f.q.upper(), reference))
    return _join_process(select(*columns).select_from(Process)).where(*where)


def incidents(f: Filters, scope: Scope, *columns: Any) -> Rows:
    where = [scope.incidents(), *_between(Incident.opened_at, f)]
    if f.source:
        where.append(Source.source_key == f.source)
    if f.interface:
        where.append(Interface.interface_key == f.interface)
    if f.process_type:
        where.append(Process.process_type == f.process_type)
    if f.partner:
        where.append(or_(Sender.partner_key == f.partner, Receiver.partner_key == f.partner))
    if f.team:
        where.append(Incident.owner_team == f.team)
    # Direction of the opening request, taken from the interface definition.
    if f.sender:
        where.append(Interface.sender_role == f.sender)
    if f.receiver:
        where.append(Interface.receiver_role == f.receiver)
    if f.status == ACTIVE:
        where.append(Incident.status.in_(ACTIVE_INCIDENT_STATUSES))
    elif f.status:
        where.append(Incident.status == f.status)
    if f.priority:
        where.append(Incident.priority == f.priority)
    if f.code:
        where.append(Incident.rule_code == f.code)
    if f.q:
        query = f.q.upper()
        where.append(
            or_(
                func.upper(Incident.incident_key) == query,
                func.upper(Process.process_key) == query,
                func.upper(Source.source_key) == query,
            )
        )
    return (
        select(*columns)
        .select_from(Incident)
        .join(Source, Source.id == Incident.source_id)
        .outerjoin(Process, Process.id == Incident.process_id)
        .outerjoin(Interface, Interface.id == Incident.interface_id)
        .outerjoin(Sender, Sender.id == Process.sender_partner_id)
        .outerjoin(Receiver, Receiver.id == Process.receiver_partner_id)
        .where(*where)
    )


def messages(f: Filters, scope: Scope, *columns: Any) -> Rows:
    where: list[ColumnElement[bool]] = [
        Message.workspace_id == scope.workspace_id,
        *_between(Message.first_observed_at, f),
        *_with_incident(f, scope),
    ]
    if scope.team is not None:
        where += [Message.process_id.is_not(None), scope.processes(Message.process_id)]
    if f.source:
        where.append(Source.source_key == f.source)
    if f.interface:
        where.append(Interface.interface_key == f.interface)
    if f.process_type:
        where.append(Process.process_type == f.process_type)
    if f.partner:
        where.append(or_(Sender.partner_key == f.partner, Receiver.partner_key == f.partner))
    if f.team:
        where.append(belongs(Message.process_id, _team_incidents(f.team, scope)))
    if f.sender:
        where.append(Message.sender_role == f.sender)
    if f.receiver:
        where.append(Message.receiver_role == f.receiver)
    if f.status:
        where.append(Message.technical_status == f.status)
    if f.q:
        query = f.q.upper()
        by_event = exists().where(
            Observation.source_id == Message.source_id,
            Observation.message_id == Message.message_id,
            Observation.event_id == f.q,
        )
        where.append(
            or_(
                func.upper(Message.message_id) == query,
                func.upper(Message.operation_id) == query,
                func.upper(Process.process_key) == query,
                by_event,
            )
        )
    return (
        select(*columns)
        .select_from(Message)
        .join(Source, Source.id == Message.source_id)
        .outerjoin(Process, Process.id == Message.process_id)
        .outerjoin(Interface, Interface.id == Message.interface_id)
        .outerjoin(Sender, Sender.id == Process.sender_partner_id)
        .outerjoin(Receiver, Receiver.id == Process.receiver_partner_id)
        .where(*where)
    )


VIOLATED = "VIOLATED"
OVERDUE = "OVERDUE"


def deadlines(f: Filters, scope: Scope, *columns: Any) -> Rows:
    where = _process_conditions(f, scope) + _between(Deadline.started_at, f) + _with_incident(f, scope)
    if f.status == VIOLATED:
        where.append(Deadline.breached_at.is_not(None))
    elif f.status == OVERDUE:
        where.append(Deadline.state == DeadlineState.BREACHED)
    elif f.status:
        where.append(Deadline.state == f.status)
    if f.q:
        where.append(func.upper(Process.process_key) == f.q.upper())
    statement = select(*columns).select_from(Deadline).join(Process, Process.id == Deadline.process_id)
    return _join_process(statement).where(*where)


async def page(
    session: AsyncSession,
    statement: Rows,
    f: ListFilters,
    sorting: dict[str, Any],
    default: str,
    tie: Any,
) -> tuple[list[Any], int]:
    """Stable paging: whitelisted sort column plus unique tiebreaker."""
    if f.sort and f.sort not in sorting:
        raise Unprocessable("UNKNOWN_SORT", "Nach diesem Feld kann nicht sortiert werden.")
    column = sorting[f.sort or default]
    total = await session.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    order = column.asc() if f.direction == "asc" else column.desc()
    rows = await session.execute(
        statement.order_by(order.nulls_last(), tie).limit(f.page_size).offset((f.page - 1) * f.page_size)
    )
    return list(rows), total


async def count(session: AsyncSession, statement: Rows) -> int:
    return await session.scalar(select(func.count()).select_from(statement.subquery())) or 0


priority_rank = case(
    {Priority.CRITICAL: 0, Priority.HIGH: 1, Priority.MEDIUM: 2, Priority.LOW: 3},
    value=Incident.priority,
    else_=4,
)


async def find_process(session: AsyncSession, scope: Scope, reference: str) -> Process:
    process = await session.scalar(
        select(Process).where(
            Process.workspace_id == scope.workspace_id,
            scope.processes(),
            _by_reference(Process.id, Process.process_key, reference),
        )
    )
    if process is None:
        raise NotFound("Vorgang")
    return process


async def find_incident(session: AsyncSession, scope: Scope, reference: str) -> Incident:
    incident = await session.scalar(
        select(Incident).where(
            scope.incidents(), _by_reference(Incident.id, Incident.incident_key, reference)
        )
    )
    if incident is None:
        raise NotFound("Störung")
    return incident


def _by_reference(id_column: Any, key_column: Any, reference: str) -> ColumnElement[bool]:
    try:
        return or_(id_column == uuid.UUID(reference), key_column == reference)
    except ValueError:
        return key_column == reference  # type: ignore[no-any-return]


# --- figures --------------------------------------------------------------------------------------


async def figures(session: AsyncSession, f: Filters, scope: Scope) -> dict[str, Any]:
    """Definitions are documented in docs/metrics.md. ``None`` means 'Keine Daten', never 0 or 100 %.

    Every figure follows the same filter: incident figures directly, process and message figures
    through ``_behind``, which includes the processes that a source outage affects.
    """
    base = _common(f)
    active = incidents(f, scope, Incident.id).where(Incident.status.in_(ACTIVE_INCIDENT_STATUSES))
    by_status = {
        status: number
        for status, number in await session.execute(
            _behind(messages(base, scope, Message.technical_status, func.count()), f, scope).group_by(
                Message.technical_status
            )
        )
    }
    failed, completed = by_status.get("FAILED", 0), by_status.get("COMPLETED", 0)
    by_business = {
        status: number
        for status, number in await session.execute(
            _behind(processes(base, scope, Process.business_status, func.count()), f, scope).group_by(
                Process.business_status
            )
        )
    }
    redeliveries = await session.scalar(_redeliveries(f, scope))
    return {
        "active_incidents": await count(session, active),
        "critical_incidents": await count(session, active.where(Incident.priority == Priority.CRITICAL)),
        "overdue_waits": await count(
            session,
            _behind(deadlines(base.model_copy(update={"status": OVERDUE}), scope, Deadline.id), f, scope),
        ),
        "violated_deadlines": await count(
            session,
            _behind(deadlines(base.model_copy(update={"status": VIOLATED}), scope, Deadline.id), f, scope),
        ),
        "technical_failure": {
            "failed": failed,
            "completed": completed,
            "rate": failed / (failed + completed) if failed + completed else None,
            "outside_denominator": {
                k: v for k, v in sorted(by_status.items()) if k not in ("FAILED", "COMPLETED")
            },
        },
        "processes": {status.value: by_business.get(status, 0) for status in BusinessStatus},
        "redeliveries": redeliveries or 0,
        "time_to_assign": await _duration(session, f, scope, Incident.first_assigned_at),
        "time_to_resolve": await _duration(session, f, scope, Incident.first_resolved_at),
    }


def _common(f: Filters) -> Filters:
    """The part of the filter that incidents, processes and messages share."""
    return f.model_copy(update={"status": None, "priority": None, "code": None, "q": None})


def _behind(statement: Rows, f: Filters, scope: Scope) -> Rows:
    """With a filter that only incidents know, keep the processes behind the matching incidents."""
    if not (f.status or f.priority or f.code or f.q):
        return statement
    return statement.where(belongs(Process.id, incidents(f, scope, Incident.id)))


def _redeliveries(f: Filters, scope: Scope) -> Rows:
    linked = _behind(messages(_common(f), scope, Message.source_id, Message.message_id), f, scope)
    # Not correlated: the database reads the filtered messages once instead of once per repeated event.
    of_message = tuple_(Observation.source_id, Observation.message_id).in_(linked)
    # The message id is optional. Without one the event itself has to lie in the period.
    any_time = _common(f).model_copy(update={"from_": None, "to": None})
    of_process = and_(
        Observation.message_id.is_(None),
        Observation.process_id.in_(_behind(processes(any_time, scope, Process.id), f, scope)),
        *_between(Observation.occurred_at, f),
    )
    return (
        select(func.sum(InboxEvent.redelivery_count))
        .join(Observation, Observation.inbox_id == InboxEvent.id)
        .where(
            InboxEvent.workspace_id == scope.workspace_id,
            InboxEvent.redelivery_count > 0,
            or_(of_message, of_process),
        )
    )


async def _duration(session: AsyncSession, f: Filters, scope: Scope, end: Any) -> dict[str, Any]:
    """Incidents opened in the period. Open intervals are counted but excluded from the percentiles.

    An incident that was closed without this step will never reach it, so it is not open either.
    """
    seconds = func.extract("epoch", end - Incident.opened_at)
    row = (
        await session.execute(
            incidents(
                f,
                scope,
                func.percentile_cont(0.5).within_group(seconds),
                func.percentile_cont(0.95).within_group(seconds),
                func.count(end),
                func.count().filter(end.is_(None), Incident.status != IncidentStatus.CLOSED),
            )
        )
    ).one()
    return {
        "median_seconds": float(row[0]) if row[0] is not None else None,
        "p95_seconds": float(row[1]) if row[1] is not None else None,
        "sample_size": row[2],
        "open_intervals": row[3],
    }


async def message_series(session: AsyncSession, f: Filters, scope: Scope, now: datetime) -> dict[str, Any]:
    base = _common(f)
    hourly = f.from_ is not None and (min(f.to or now, now) - f.from_).total_seconds() <= 48 * 3600
    unit = "hour" if hourly else "day"
    bucket = func.date_trunc(unit, Message.first_observed_at, BERLIN.key)
    rows = await session.execute(
        messages(
            base,
            scope,
            bucket.label("bucket"),
            func.count(),
            func.count().filter(Message.technical_status == "FAILED"),
        )
        .group_by("bucket")
        .order_by("bucket")
    )
    counted = {at.astimezone(UTC): (total, failed) for at, total, failed in rows}
    if not counted:
        return {"unit": unit, "points": []}
    first, last = min(counted), max(counted)
    start = min(first, _bucket_start(f.from_, unit)) if f.from_ else first
    end = max(last, _bucket_start(min(f.to - timedelta(microseconds=1), now) if f.to else now, unit))
    if end - start <= MAX_SERIES:
        # Quiet periods around the messages show as zero, so a feed that stopped is visible.
        first, last = start, end
    points = []
    for at in _buckets(first, last, unit):
        total, failed = counted.get(at, (0, 0))
        points.append({"at": at, "messages": total, "failed": failed})
    return {"unit": unit, "points": points}


MAX_SERIES = timedelta(days=400)


def _bucket_start(at: datetime, unit: str) -> datetime:
    local = at.astimezone(BERLIN).replace(minute=0, second=0, microsecond=0)
    return (local if unit == "hour" else local.replace(hour=0)).astimezone(UTC)


def _buckets(first: datetime, last: datetime, unit: str) -> Iterator[datetime]:
    """Every period from first to last, so a quiet day shows as zero instead of disappearing."""
    if unit == "hour":
        while first <= last:
            yield first
            first += timedelta(hours=1)
        return
    # Local calendar days: a day with a clock change lasts 23 or 25 hours.
    day = first.astimezone(BERLIN).date()
    while (at := datetime.combine(day, time(), BERLIN).astimezone(UTC)) <= last:
        yield at
        day += timedelta(days=1)
