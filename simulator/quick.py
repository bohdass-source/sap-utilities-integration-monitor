"""Main story PROC-2026-00482 and the acceptance scenarios S01-S12. Expectations are written by hand."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from simulator.model import (
    IDENT,
    MASTER,
    METER,
    SWITCH,
    Case,
    Delivery,
    ExpectedIncident,
    Release,
    Scenario,
    minutes,
)


def _t(hour: int, minute: int, second: int = 0, day: int = 15) -> datetime:
    return datetime(2026, 1, day, hour, minute, second, tzinfo=UTC)


def main_story() -> Scenario:
    case = Case(
        "0482",
        SWITCH,
        source="sim-lf-01",
        interface="IF-LF-NB-01",
        partner="NB-001",
        process_id="PROC-2026-00482",
    )
    request = case.message("01")
    case.add(
        _t(9, 0),
        "MALO_IDENT_REQUEST",
        "ID",
        msg=request,
        tech="PROCESSING",
        malo_id_present=False,
        attempt_no=1,
    )
    case.add(
        _t(9, 1),
        "MALO_IDENT_REQUEST",
        "ID",
        msg=request,
        http_status=200,
        malo_id_present=False,
        attempt_no=1,
    )
    case.add(
        _t(9, 3),
        "MALO_IDENT_RESPONSE",
        "ID",
        msg=case.message("03"),
        inbound=True,
        http_status=200,
        business_outcome="IDENTIFIED",
        malo_id_present=True,
    )
    for attempt in range(1, 5):
        case.add(
            _t(9, 3 + attempt),
            "LIEFERBEGINN_SUBMIT",
            "LB",
            msg=case.message(f"{3 + attempt:02d}"),
            tech="FAILED",
            business_outcome="VALIDATION_REJECTED",
            http_status=422,
            error_code="MISSING_MALO_ID",
            error="Missing Marktlokations-ID",
            malo_id_present=False,
            attempt_no=attempt,
            message_version=1,
        )
    initial = list(case.deliveries)
    case.deliveries.clear()
    case.add(
        _t(9, 16),
        "LIEFERBEGINN_SUBMIT",
        "LB",
        msg=case.message("08"),
        http_status=200,
        malo_id_present=True,
        attempt_no=1,
        message_version=2,
    )
    corrected = tuple(case.deliveries)
    case.deliveries.clear()
    case.add(
        _t(9, 18),
        "LIEFERBEGINN_CONFIRM",
        "LB",
        msg=case.message("09"),
        inbound=True,
        http_status=200,
        business_outcome="ACCEPTED",
        malo_id_present=True,
    )
    confirmed = tuple(case.deliveries)
    return Scenario(
        id="MAIN",
        title_de="Lieferantenwechsel blockiert: MaLo-ID fehlt in der Folgeanfrage",
        code="MISSING_MALO_ID",
        deliveries=initial,
        releases=[
            Release("MAIN", 1, "Korrigierten Eingang simulieren", _t(9, 17), corrected),
            Release("MAIN", 2, "Fachliche Bestätigung simulieren", _t(9, 19), confirmed),
        ],
        processes={case.process_id: "BLOCKED"},
        incidents=[
            ExpectedIncident("MISSING_MALO_ID", occurrences=4, priority="HOCH", process_id=case.process_id)
        ],
    )


def _ident(case: Case, start: datetime, reply_after: float | None = 4, *, op: str = "ID") -> None:
    case.add(start, "MALO_IDENT_REQUEST", op, msg=case.message("01"), http_status=200, malo_id_present=False)
    if reply_after is not None:
        case.add(
            start + minutes(reply_after),
            "MALO_IDENT_RESPONSE",
            op,
            msg=case.message("02"),
            inbound=True,
            http_status=200,
            business_outcome="IDENTIFIED",
            malo_id_present=True,
        )


def _isu(number: str, process_type: str) -> Case:
    interface = {IDENT: "IF-LF-NB-02", MASTER: "IF-LF-NB-03", SWITCH: "IF-LF-NB-01"}[process_type]
    return Case(number, process_type, source="sim-lf-01", interface=interface, partner="NB-002")


def _s4_meter(number: str) -> Case:
    return Case(number, METER, source="sim-lf-02", interface="IF-ERP-MW-01", partner="MSB-001")


def acceptance() -> list[Scenario]:
    out: list[Scenario] = []

    case = _isu("00101", IDENT)
    _ident(case, _t(8, 0))
    out.append(_scenario("S01", "MaLo-ID eindeutig ermittelt", case, "COMPLETED"))

    case = _isu("00102", IDENT)
    _ident(case, _t(8, 50), None)
    out.append(
        _scenario(
            "S02",
            "Antwort des Netzbetreibers fehlt",
            case,
            "WAITING_FOR_REPLY",
            ExpectedIncident("REPLY_MISSING_IDENT"),
            code="REPLY_MISSING_IDENT",
        )
    )

    case = _isu("00122", IDENT)
    _ident(case, _t(9, 4, 30), None)
    waiting = _scenario("S02W", "Antwort steht aus, Warnschwelle erreicht", case, "WAITING_FOR_REPLY")
    waiting.releases = [Release("S02W", 1, "Interne Frist ablaufen lassen", _t(9, 20))]
    out.append(waiting)

    case = _isu("00103", IDENT)
    _ident(case, _t(8, 5))
    repeated = case.deliveries[-1]
    case.deliveries.append(Delivery(repeated.source, _t(8, 20), dict(repeated.event)))
    duplicate = _scenario("S03", "Antwort zweimal zugestellt", case, "COMPLETED", code="DUPLICATE_DELIVERY")
    duplicate.redelivered = [repeated.event["event_id"]]
    out.append(duplicate)

    case = _isu("00104", IDENT)
    _ident(case, _t(8, 10))
    original = case.deliveries[-1]
    changed = {**original.event, "business_outcome": "AMBIGUOUS", "malo_id_present": False}
    case.deliveries.append(Delivery(original.source, _t(8, 25), changed))
    conflict = _scenario(
        "S04",
        "Zwei Fassungen desselben Ereignisses",
        case,
        "COMPLETED",
        ExpectedIncident("EVENT_CONFLICT"),
        code="EVENT_CONFLICT",
    )
    conflict.quarantined = [original.event["event_id"]]
    out.append(conflict)

    case = Case("00105", MASTER, source="sim-cpi-01", interface="IF-CPI-SD-01", partner="NB-003")
    _master(case, _t(8, 15), 5)
    out.append(_scenario("S05", "Protokoll erst beim dritten Versuch lesbar", case, "COMPLETED"))

    case = Case("00106", METER, source="sim-msb-02", interface="IF-MSB-MW-02", partner="MSB-002")
    case.add(_t(8, 40), "MESSWERT_EXPECTED", "MW1", inbound=True)
    outage = _scenario(
        "S06", "Zugriff auf das MSB-Protokoll verweigert", case, "UNKNOWN", code="COLLECT_UNAUTHORIZED"
    )
    outage.incidents = [
        ExpectedIncident("COLLECT_UNAUTHORIZED", priority="KRITISCH", source_id="sim-msb-02", affected=1)
    ]
    out.append(outage)

    case = _s4_meter("00107")
    _meter(case, _t(8, 10), "MW1", failure="METER_PROCESSING_FAILED")
    out.append(
        _scenario(
            "S07",
            "Messwerte im Zielsystem nicht verarbeitet",
            case,
            "BLOCKED",
            ExpectedIncident("METER_PROCESSING_FAILED", priority="HOCH"),
            code="METER_PROCESSING_FAILED",
        )
    )

    case = _isu("00108", MASTER)
    _master(case, _t(7, 30), 22)
    out.append(
        _scenario(
            "S08",
            "Bestätigung kam nach der internen Frist",
            case,
            "COMPLETED",
            ExpectedIncident("REPLY_MISSING_MASTER_DATA", recovered=True),
            code="REPLY_MISSING_MASTER_DATA",
        )
    )

    case = _isu("00109", MASTER)
    _master(case, _t(8, 20), 6, outcome="REJECTED")
    out.append(
        _scenario(
            "S09",
            "Änderung fachlich abgelehnt",
            case,
            "REJECTED",
            ExpectedIncident("MASTER_DATA_REJECTED"),
            code="MASTER_DATA_REJECTED",
        )
    )

    case = _isu("00110", IDENT)
    _ident(case, _t(8, 25), 3)
    request, reply = case.deliveries
    case.deliveries = [
        Delivery(reply.source, _t(8, 29), reply.event),
        Delivery(request.source, _t(8, 31), request.event),
    ]
    out.append(_scenario("S10", "Antwort traf vor der Anfrage ein", case, "COMPLETED"))

    out.append(_unmatched_reply())
    out.append(_new_episode())
    return out


def _unmatched_reply() -> Scenario:
    scenario = Scenario("S11", "Antwort passt zu zwei Vorgängen", code="REPLY_UNMATCHED")
    for number in ("00111", "00131"):
        case = _isu(number, SWITCH)
        _ident(case, _t(9, 2), 3)
        case.add(
            _t(9, 8),
            "LIEFERBEGINN_SUBMIT",
            "LB",
            msg=case.message("03"),
            http_status=200,
            malo_id_present=True,
        )
        for delivery in case.deliveries:
            delivery.event["correlation_id"] = "CORR-S11-SHARED"
        scenario.deliveries += case.deliveries
        scenario.processes[case.process_id] = "WAITING_FOR_REPLY"
    reply = _isu("S11", SWITCH)
    event = reply.add(
        _t(9, 12),
        "LIEFERBEGINN_CONFIRM",
        "LB",
        msg=reply.message("01"),
        inbound=True,
        http_status=200,
        business_outcome="ACCEPTED",
    )
    event["correlation_id"] = "CORR-S11-SHARED"
    del event["process_id"], event["operation_id"]
    scenario.deliveries += reply.deliveries
    scenario.unassigned = [event["event_id"]]
    return scenario


def _new_episode() -> Scenario:
    case = _s4_meter("00112")
    _meter(case, _t(9, 40, day=13), "MW1", failure="METER_PLAUSIBILITY_FAILED")
    first_failure = case.deliveries[-1]
    case.add(
        _t(10, 40, day=13),
        "MESSWERT_PROCESSED",
        "MW1",
        msg=case.message("MW1-03"),
        inbound=True,
        business_outcome="PROCESSED",
        attempt_no=2,
    )
    case.add(
        _t(8, 20),
        "MESSWERT_PROCESSED",
        "MW1",
        msg=case.message("MW1-04"),
        inbound=True,
        tech="FAILED",
        business_outcome="PROCESSING_ERROR",
        error_code="METER_PLAUSIBILITY_FAILED",
        error="Plausibility check failed",
        attempt_no=3,
    )
    # An old copy of the first failure arrives again and must not open a third episode.
    case.deliveries.append(Delivery(first_failure.source, _t(8, 30), dict(first_failure.event)))
    scenario = _scenario(
        "S12",
        "Fehler tritt nach dem Abschluss erneut auf",
        case,
        "BLOCKED",
        ExpectedIncident("METER_PLAUSIBILITY_FAILED", status="CLOSED", recovered=True, episode=1),
        ExpectedIncident("METER_PLAUSIBILITY_FAILED", episode=2),
        code="METER_PLAUSIBILITY_FAILED",
    )
    scenario.redelivered = [first_failure.event["event_id"]]
    scenario.actions = [
        handle(
            case.process_id,
            "METER_PLAUSIBILITY_FAILED",
            "CLOSED",
            _t(10, 5, day=13),
            "Prüfgrenzen angepasst, Verarbeitung erfolgreich wiederholt.",
        )
    ]
    return scenario


def handle(
    process_id: str, code: str, target: str, assigned_at: datetime, reason: str, kind: str | None = None
) -> dict[str, Any]:
    """A scripted decision of the demo director. Resolution follows 60 minutes after assignment."""
    return {
        "process_id": process_id,
        "code": code,
        "target": target,
        "assigned_at": assigned_at.isoformat(),
        "resolved_at": (assigned_at + minutes(60)).isoformat(),
        "reason": reason,
        "kind": kind,
    }


def _master(case: Case, start: datetime, reply_after: float, outcome: str = "ACCEPTED") -> None:
    case.add(start, "STAMMDATEN_SUBMIT", "SD", msg=case.message("01"), http_status=200)
    extra: dict[str, Any] = (
        {"error_code": "MASTER_DATA_REJECTED", "error": "Change rejected"} if outcome == "REJECTED" else {}
    )
    case.add(
        start + minutes(reply_after),
        "STAMMDATEN_CONFIRM",
        "SD",
        msg=case.message("02"),
        inbound=True,
        http_status=200,
        business_outcome=outcome,
        **extra,
    )


def _meter(case: Case, start: datetime, op: str, failure: str | None = None) -> None:
    case.add(start, "MESSWERT_EXPECTED", op, inbound=True)
    case.add(
        start + minutes(5),
        "MESSWERT_RECEIVED",
        op,
        msg=case.message(f"{op}-01"),
        inbound=True,
        http_status=200,
        melo_id_present=True,
    )
    if failure:
        case.add(
            start + minutes(8),
            "MESSWERT_PROCESSED",
            op,
            msg=case.message(f"{op}-02"),
            inbound=True,
            tech="FAILED",
            business_outcome="PROCESSING_ERROR",
            error_code=failure,
            error="Meter data processing failed",
            attempt_no=1,
        )
    else:
        case.add(
            start + minutes(8),
            "MESSWERT_PROCESSED",
            op,
            msg=case.message(f"{op}-02"),
            inbound=True,
            business_outcome="PROCESSED",
        )


def _scenario(
    scenario_id: str,
    title: str,
    case: Case,
    status: str,
    *expected: ExpectedIncident,
    code: str | None = None,
) -> Scenario:
    for incident in expected:
        incident.process_id = case.process_id
    return Scenario(
        id=scenario_id,
        title_de=title,
        code=code,
        deliveries=case.deliveries,
        processes={case.process_id: status},
        incidents=list(expected),
    )


def quick_scenarios() -> list[Scenario]:
    return [main_story(), *acceptance()]


def isolated_scenarios() -> list[Scenario]:
    """Second tenant. It reuses the external id PROC-2026-00482 to prove that keys are tenant-scoped."""
    same_key = _isu("0482", IDENT)
    same_key.process_id = "PROC-2026-00482"
    _ident(same_key, _t(8, 0))
    rejected = _isu("90001", MASTER)
    _master(rejected, _t(8, 5), 4, outcome="REJECTED")
    return [
        _scenario("ISO1", "Gleiche Vorgangsnummer, anderer Mandant", same_key, "COMPLETED"),
        _scenario(
            "ISO2",
            "Ablehnung im zweiten Mandanten",
            rejected,
            "REJECTED",
            ExpectedIncident("MASTER_DATA_REJECTED"),
            code="MASTER_DATA_REJECTED",
        ),
    ]
