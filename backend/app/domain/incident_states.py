"""Incident state machine with the roles that may trigger each transition."""

from app.domain.enums import IncidentStatus as S
from app.domain.enums import Role

_WORKERS = frozenset({Role.ADMIN, Role.SAP_CONSULTANT, Role.IT_SUPPORT})
_APPROVERS = frozenset({Role.ADMIN, Role.SAP_CONSULTANT})

TRANSITIONS: dict[tuple[S, S], frozenset[Role]] = {
    (S.OPEN, S.ACKNOWLEDGED): _WORKERS,
    (S.OPEN, S.IN_PROGRESS): _WORKERS,
    (S.ACKNOWLEDGED, S.IN_PROGRESS): _WORKERS,
    (S.ACKNOWLEDGED, S.RESOLVED): _WORKERS,
    (S.IN_PROGRESS, S.RESOLVED): _WORKERS,
    (S.RESOLVED, S.IN_PROGRESS): _WORKERS,
    (S.RESOLVED, S.CLOSED): _APPROVERS,
    # Only as a documented false alarm; the service enforces the resolution kind.
    (S.OPEN, S.CLOSED): _APPROVERS,
    (S.ACKNOWLEDGED, S.CLOSED): _APPROVERS,
    (S.IN_PROGRESS, S.CLOSED): _APPROVERS,
}


def allowed_targets(status: S, role: Role) -> list[S]:
    return [target for (source, target), roles in TRANSITIONS.items() if source is status and role in roles]
