"""Scenario building blocks. This package must never import ``app``: it is the independent reference."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

SEED = 42
AS_OF = datetime(2026, 1, 15, 9, 15, tzinfo=UTC)
PHASE_ONE = datetime(2026, 1, 14, 12, 0, tzinfo=UTC)
FAULTS_FROM = datetime(2026, 1, 15, 0, 0, tzinfo=UTC)

SWITCH = "Lieferantenwechsel"
IDENT = "MaLo-ID-Ermittlung"
METER = "Messwertübermittlung"
MASTER = "Stammdatenänderung"


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Delivery:
    """One feed entry. ``available_at`` may differ from the business time of the event."""

    source: str
    available_at: datetime
    event: dict[str, Any]


@dataclass(frozen=True)
class Release:
    """A controlled continuation: new feed entries plus the demo time at which they become visible."""

    scenario: str
    step: int
    label_de: str
    clock: datetime
    deliveries: tuple[Delivery, ...] = ()

    @property
    def key(self) -> str:
        return f"{self.scenario}:{self.step}"


@dataclass
class ExpectedIncident:
    code: str
    status: str = "OPEN"
    recovered: bool = False
    occurrences: int = 1
    episode: int = 1
    priority: str = "MITTEL"
    process_id: str | None = None
    source_id: str | None = None
    affected: int = 0


@dataclass
class Scenario:
    id: str
    title_de: str
    code: str | None = None
    deliveries: list[Delivery] = field(default_factory=list)
    releases: list[Release] = field(default_factory=list)
    actions: list[dict[str, Any]] = field(default_factory=list)
    processes: dict[str, str] = field(default_factory=dict)
    incidents: list[ExpectedIncident] = field(default_factory=list)
    unassigned: list[str] = field(default_factory=list)
    quarantined: list[str] = field(default_factory=list)
    redelivered: list[str] = field(default_factory=list)


class Case:
    """Writes the event history of one process with stable, readable identifiers."""

    def __init__(
        self,
        number: str,
        process_type: str,
        *,
        source: str,
        interface: str,
        partner: str,
        supplier: str = "LF-001",
        process_id: str | None = None,
    ) -> None:
        self.number = number
        self.process_id = process_id or f"PROC-2026-{number}"
        self.process_type = process_type
        self.source = source
        self.interface = interface
        self.partner = partner
        self.partner_role = partner.split("-")[0]
        self.supplier = supplier
        self.deliveries: list[Delivery] = []
        self._events = 0

    def add(
        self,
        at: datetime,
        step: str,
        op: str,
        *,
        msg: str | None = None,
        inbound: bool = False,
        tech: str = "COMPLETED",
        available_at: datetime | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        self._events += 1
        ours, theirs = ("LF", self.supplier), (self.partner_role, self.partner)
        sender, receiver = (theirs, ours) if inbound else (ours, theirs)
        event = {
            "schema_version": 1,
            "source_id": self.source,
            "event_id": f"EV-{self.number}-{self._events:02d}",
            "message_id": msg,
            "operation_id": f"OP-{self.number}-{op}",
            "correlation_id": f"CORR-{self.number}",
            "process_id": self.process_id,
            "process_type": self.process_type,
            "step": step,
            "interface_id": self.interface,
            "sender_role": sender[0],
            "receiver_role": receiver[0],
            "sender_partner_id": sender[1],
            "receiver_partner_id": receiver[1],
            "occurred_at": iso(at),
            "technical_status": tech,
            **extra,
        }
        event = {key: value for key, value in event.items() if value is not None}
        self.deliveries.append(Delivery(self.source, available_at or at, event))
        return event

    def message(self, suffix: str) -> str:
        return f"MSG-{self.number}-{suffix}"


def minutes(value: float) -> timedelta:
    return timedelta(minutes=value)
