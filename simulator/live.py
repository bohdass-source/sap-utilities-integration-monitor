"""Endless feed for workspaces on the system clock. One case per slot, derived from the slot number only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from simulator.model import IDENT, MASTER, SWITCH, Case, Delivery, minutes
from simulator.quick import _ident, _isu, _master, _meter, _s4_meter

SLOT = timedelta(minutes=2)
EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
EVENTS_PER_SLOT = 16


def slot_deliveries(slot: int) -> list[Delivery]:
    start = EPOCH + SLOT * slot
    number = f"L{slot:07d}"
    kind = slot % 8
    case: Case
    if kind in (0, 1):
        case = _isu(number, IDENT)
        _ident(case, start, 3)
    elif kind == 2:
        case = _isu(number, MASTER)
        _master(case, start, 4)
    elif kind == 3:
        case = _s4_meter(number)
        _meter(case, start, "MW1")
    elif kind == 4:
        case = _isu(number, SWITCH)
        _ident(case, start, 2)
        for attempt in (1, 2):
            case.add(start + minutes(2 + attempt), "LIEFERBEGINN_SUBMIT", "LB",
                     msg=case.message(f"F{attempt}"), tech="FAILED", business_outcome="VALIDATION_REJECTED",
                     http_status=422, error_code="MISSING_MALO_ID", error="Missing Marktlokations-ID",
                     malo_id_present=False, attempt_no=attempt)  # fmt: skip
    elif kind == 5:
        case = _isu(number, IDENT)
        _ident(case, start, None)
    elif kind == 6:
        case = _s4_meter(number)
        _meter(case, start, "MW1", failure="METER_PROCESSING_FAILED")
    else:
        case = _isu(number, MASTER)
        _master(case, start, 5, outcome="REJECTED")
    return case.deliveries


def feed(source: str, after: int, since: datetime, as_of: datetime, limit: int) -> list[tuple[int, Delivery]]:
    """Only slots whose events all lie in the past are delivered, so positions never appear out of order."""
    first = max(after // EVENTS_PER_SLOT, (since - EPOCH) // SLOT)
    last = (as_of - minutes(10) - EPOCH) // SLOT
    entries: list[tuple[int, Delivery]] = []
    for slot in range(first, last + 1):
        for index, delivery in enumerate(slot_deliveries(slot)):
            position = slot * EVENTS_PER_SLOT + index + 1
            if delivery.source == source and position > after:
                entries.append((position, delivery))
        if len(entries) > limit:
            break
    return entries
