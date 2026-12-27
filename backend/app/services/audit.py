import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import trace_id_var
from app.persistence.models import AuditEvent, StreamEvent


@dataclass(frozen=True)
class Actor:
    label: str
    type: str = "SYSTEM"  # USER | SYSTEM | SOURCE
    id: uuid.UUID | None = None


SYSTEM = Actor("System")
DEMO_DIRECTOR = Actor("Demo-Regie (Simulation)")


def record(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    actor: Actor,
    action: str,
    object_type: str,
    object_id: str,
    at: datetime,
    **diff: object,
) -> None:
    """Callers pass only whitelisted, already redacted values; payloads and secrets never go in here."""
    session.add(
        AuditEvent(
            workspace_id=workspace_id,
            actor_id=actor.id,
            actor_label=actor.label,
            actor_type=actor.type,
            action=action,
            object_type=object_type,
            object_id=object_id,
            trace_id=trace_id_var.get(),
            diff=diff,
            at=at,
        )
    )


def publish(session: AsyncSession, workspace_id: uuid.UUID, kind: str, object_id: uuid.UUID) -> None:
    session.add(StreamEvent(workspace_id=workspace_id, kind=kind, object_id=object_id))
