"""Process definitions of the simulator contract.

``requires_malo`` is set only on the follow-up step. The initial identification request is expected to
arrive *without* a MaLo-ID, so a missing identifier there is never an error.
"""

from dataclasses import dataclass
from enum import StrEnum

from app.domain.enums import BusinessOutcome as Out
from app.domain.enums import ProcessType


class StepKind(StrEnum):
    REQUEST = "REQUEST"
    REPLY = "REPLY"


@dataclass(frozen=True)
class StepDef:
    code: str
    label_de: str
    kind: StepKind
    process_types: tuple[ProcessType, ...]
    opens_process: bool = False
    reply_step: str | None = None
    requires_malo: bool = False
    requires_melo: bool = False
    positive: tuple[Out, ...] = ()
    completes: tuple[ProcessType, ...] = ()
    missing_reply_code: str | None = None
    rejected_code: str | None = None


_STEPS = (
    StepDef(
        "MALO_IDENT_REQUEST",
        "Anfrage MaLo-ID",
        StepKind.REQUEST,
        (ProcessType.MALO_IDENT, ProcessType.SUPPLIER_SWITCH),
        opens_process=True,
        reply_step="MALO_IDENT_RESPONSE",
        missing_reply_code="REPLY_MISSING_IDENT",
    ),
    StepDef(
        "MALO_IDENT_RESPONSE",
        "Antwort MaLo-ID",
        StepKind.REPLY,
        (ProcessType.MALO_IDENT, ProcessType.SUPPLIER_SWITCH),
        positive=(Out.IDENTIFIED,),
        completes=(ProcessType.MALO_IDENT,),
        rejected_code="MALO_NOT_FOUND",
    ),
    StepDef(
        "LIEFERBEGINN_SUBMIT",
        "Anmeldung Lieferbeginn",
        StepKind.REQUEST,
        (ProcessType.SUPPLIER_SWITCH,),
        reply_step="LIEFERBEGINN_CONFIRM",
        requires_malo=True,
        missing_reply_code="REPLY_MISSING_SUPPLY_START",
    ),
    StepDef(
        "LIEFERBEGINN_CONFIRM",
        "Bestätigung Lieferbeginn",
        StepKind.REPLY,
        (ProcessType.SUPPLIER_SWITCH,),
        positive=(Out.ACCEPTED,),
        completes=(ProcessType.SUPPLIER_SWITCH,),
        rejected_code="SUPPLY_START_REJECTED",
    ),
    StepDef(
        "MESSWERT_EXPECTED",
        "Erwarteter Messwerteingang",
        StepKind.REQUEST,
        (ProcessType.METER_DATA,),
        opens_process=True,
        reply_step="MESSWERT_RECEIVED",
        missing_reply_code="METER_DATA_MISSING",
    ),
    StepDef(
        "MESSWERT_RECEIVED",
        "Messwerteingang",
        StepKind.REPLY,
        (ProcessType.METER_DATA,),
        requires_melo=True,
    ),
    StepDef(
        "MESSWERT_PROCESSED",
        "Messwertverarbeitung",
        StepKind.REPLY,
        (ProcessType.METER_DATA,),
        positive=(Out.PROCESSED,),
        completes=(ProcessType.METER_DATA,),
        rejected_code="METER_PROCESSING_FAILED",
    ),
    StepDef(
        "STAMMDATEN_SUBMIT",
        "Stammdatenänderung gesendet",
        StepKind.REQUEST,
        (ProcessType.MASTER_DATA,),
        opens_process=True,
        reply_step="STAMMDATEN_CONFIRM",
        missing_reply_code="REPLY_MISSING_MASTER_DATA",
    ),
    StepDef(
        "STAMMDATEN_CONFIRM",
        "Antwort Stammdatenänderung",
        StepKind.REPLY,
        (ProcessType.MASTER_DATA,),
        positive=(Out.ACCEPTED,),
        completes=(ProcessType.MASTER_DATA,),
        rejected_code="MASTER_DATA_REJECTED",
    ),
)

STEPS: dict[str, StepDef] = {step.code: step for step in _STEPS}


def _request_of(step: StepDef) -> str:
    """The request a step belongs to: itself, the request it answers, or the one of its process type."""
    if step.kind is StepKind.REQUEST:
        return step.code
    requests = [s for s in _STEPS if s.kind is StepKind.REQUEST]
    answered = [s for s in requests if s.reply_step == step.code]
    return (answered or [s for s in requests if set(s.process_types) & set(step.process_types)])[0].code


REQUEST_OF: dict[str, str] = {step.code: _request_of(step) for step in _STEPS}


def step_label(code: str) -> str:
    step = STEPS.get(code)
    return step.label_de if step else code
