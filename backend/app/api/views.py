"""Mapping from rows to response models, shared by lists, details and the overview."""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import DeadlineItem, IncidentItem, MessageItem, ObservationOut, ProcessItem
from app.domain.enums import ACTIVE_INCIDENT_STATUSES
from app.domain.steps import step_label
from app.persistence.models import (
    Deadline,
    InboxEvent,
    Incident,
    IncidentAffected,
    Interface,
    Link,
    Message,
    Observation,
    PolicyVersion,
    Process,
    Source,
    User,
)
from app.services.freshness import freshness
from app.services.queries import Receiver, Scope, Sender


def process_columns(scope: Scope) -> tuple[Any, ...]:
    """The number of open incidents equals the list behind it, which shows only what the user may see."""
    open_incidents = (
        select(func.count())
        .select_from(Incident)
        .where(
            scope.incidents(),
            Incident.process_id == Process.id,
            Incident.status.in_(ACTIVE_INCIDENT_STATUSES),
        )
        .correlate(Process)
        .scalar_subquery()
    )
    return (Process, Source.source_key, Interface, Sender.name, Receiver.name, open_incidents)


def process_item(row: Any) -> ProcessItem:
    process, source, interface, sender, receiver, incidents = row
    return ProcessItem(
        id=process.id,
        process_id=process.process_key,
        process_type=process.process_type,
        business_status=process.business_status,
        technical_status=process.technical_status,
        current_step=process.current_step,
        current_step_label=step_label(process.current_step),
        sender_role=interface.sender_role if interface else None,
        receiver_role=interface.receiver_role if interface else None,
        supplier=receiver if _is_inbound(interface) else sender,
        partner=sender if _is_inbound(interface) else receiver,
        interface=interface.interface_key if interface else None,
        source=source,
        started_at=process.started_at,
        last_event_at=process.last_event_at,
        waiting_since=process.waiting_since,
        source_retry_count=process.source_retry_count,
        open_incidents=incidents,
    )


def _is_inbound(interface: Interface | None) -> bool:
    """Meter data travels towards the supplier, so its opening event names the partner as sender."""
    return interface is not None and interface.receiver_role == "LF"


MESSAGE_COLUMNS = (Message, Process.process_key, Source.source_key, Interface.interface_key)


def message_item(row: Any) -> MessageItem:
    message, process, source, interface = row
    return MessageItem.model_validate(
        {
            **{name: getattr(message, name) for name in MessageItem.model_fields if hasattr(message, name)},
            "process_id": process,
            "source": source,
            "interface": interface,
            "step_label": step_label(message.step),
        }
    )


affected_count = (
    select(func.count())
    .select_from(IncidentAffected)
    .where(IncidentAffected.incident_id == Incident.id)
    .correlate(Incident)
    .scalar_subquery()
)
assignee_name = (
    select(User.display_name).where(User.id == Incident.assignee_id).correlate(Incident).scalar_subquery()
)
INCIDENT_COLUMNS = (
    Incident,
    Process.process_key,
    Process.process_type,
    Source.source_key,
    Interface.interface_key,
    affected_count,
    assignee_name,
)


def incident_item(row: Any) -> IncidentItem:
    incident, process, process_type, source, interface, affected, assignee = row
    return IncidentItem.model_validate(
        {
            **{
                name: getattr(incident, name) for name in IncidentItem.model_fields if hasattr(incident, name)
            },
            "process_id": process,
            "process_type": process_type,
            "source": source,
            "interface": interface,
            "affected_count": affected,
            "assignee": assignee,
        }
    )


policy_version = (
    select(PolicyVersion.version)
    .where(PolicyVersion.id == Deadline.policy_version_id)
    .correlate(Deadline)
    .scalar_subquery()
)
DEADLINE_COLUMNS = (Deadline, Process, Source, Interface, Sender.name, Receiver.name, policy_version)


def deadline_item(row: Any, now: Any) -> DeadlineItem:
    deadline, process, source, interface, sender, receiver, version = row
    return DeadlineItem(
        id=deadline.id,
        process_id=process.process_key,
        process_type=process.process_type,
        operation_id=deadline.operation_id,
        step=deadline.step,
        step_label=step_label(deadline.step),
        interface=interface.interface_key if interface else None,
        partner=sender if _is_inbound(interface) else receiver,
        state=deadline.state,
        started_at=deadline.started_at,
        warn_at=deadline.warn_at,
        breach_at=deadline.breach_at,
        breached_at=deadline.breached_at,
        resolved_at=deadline.resolved_at,
        policy_version=version,
        freshness=freshness(source, now),
    )


async def observation_items(session: AsyncSession, *where: Any) -> list[ObservationOut]:
    rows = list(
        await session.execute(
            select(Observation, Source.source_key, Interface.interface_key, InboxEvent.redelivery_count)
            .join(Source, Source.id == Observation.source_id)
            .join(InboxEvent, InboxEvent.id == Observation.inbox_id)
            .outerjoin(Interface, Interface.id == Observation.interface_id)
            .where(*where)
            .order_by(Observation.occurred_at, Observation.event_id)
        )
    )
    methods = await _link_methods(session, [row[0].id for row in rows])
    return [
        ObservationOut.model_validate(
            {
                **{name: getattr(o, name) for name in ObservationOut.model_fields if hasattr(o, name)},
                "error": o.error_text,
                "source": source,
                "interface": interface,
                "step_label": step_label(o.step),
                "redelivery_count": redeliveries,
                "link_method": methods.get(o.id, "PROCESS_ID" if o.process_id else None),
            }
        )
        for o, source, interface, redeliveries in rows
    ]


async def _link_methods(session: AsyncSession, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
    return {
        observation: method
        for observation, method in await session.execute(
            select(Link.observation_id, Link.method)
            .where(Link.observation_id.in_(ids))
            .order_by(Link.created_at)
        )
    }
