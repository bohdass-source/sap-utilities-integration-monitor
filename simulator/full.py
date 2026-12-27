"""Full profile: exact target volumes on top of the quick scenarios, reproducible from the seed."""

from __future__ import annotations

import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from simulator.model import (
    IDENT,
    MASTER,
    METER,
    SWITCH,
    Case,
    Delivery,
    ExpectedIncident,
    Scenario,
    minutes,
)
from simulator.quick import _meter, handle, quick_scenarios

MESSAGES = 10_000
PROCESSES = 2_000
PER_CODE = 14
PROBLEM_SCENARIOS = 350

# Code -> (process type, priority, owner of the step that fails)
EVENT_CODES: dict[str, tuple[str, str]] = {
    "MISSING_MALO_ID": (SWITCH, "HOCH"),
    "MALO_AMBIGUOUS": (IDENT, "MITTEL"),
    "MALO_NOT_FOUND": (IDENT, "MITTEL"),
    "SUPPLY_START_REJECTED": (SWITCH, "HOCH"),
    "MASTER_DATA_REJECTED": (MASTER, "MITTEL"),
    "METER_PROCESSING_FAILED": (METER, "HOCH"),
    "METER_DATA_CONFLICT": (METER, "HOCH"),
    "METER_DEVICE_UNKNOWN": (METER, "MITTEL"),
    "METER_PLAUSIBILITY_FAILED": (METER, "MITTEL"),
    "MISSING_MELO_ID": (METER, "MITTEL"),
    "MAPPING_FIELD_INVALID": (SWITCH, "HOCH"),
    "MAPPING_CODE_UNKNOWN": (MASTER, "MITTEL"),
    "PARTNER_ENDPOINT_UNAVAILABLE": (SWITCH, "HOCH"),
    "PARTNER_TIMEOUT": (MASTER, "MITTEL"),
    "CERTIFICATE_EXPIRED": (SWITCH, "KRITISCH"),
    "UNKNOWN_CAUSE": (MASTER, "MITTEL"),
}
OVERDUE_CODES = {
    "REPLY_MISSING_IDENT": IDENT,
    "REPLY_MISSING_SUPPLY_START": SWITCH,
    "REPLY_MISSING_MASTER_DATA": MASTER,
    "METER_DATA_MISSING": METER,
}
SPECIAL_CODES = (
    "REPLY_UNMATCHED",
    "COLLECT_UNAUTHORIZED",
    "COLLECT_UNAVAILABLE",
    "EVENT_CONFLICT",
    "DUPLICATE_DELIVERY",
)
ALL_CODES = (*EVENT_CODES, *OVERDUE_CODES, *SPECIAL_CODES)

ROUTES = {
    SWITCH: (("sim-lf-01", "IF-LF-NB-01"), ("sim-cpi-01", "IF-CPI-LW-01"), ("sim-nb-01", "IF-NB-LW-01")),
    IDENT: (("sim-lf-01", "IF-LF-NB-02"), ("sim-nb-01", "IF-NB-ID-01")),
    MASTER: (
        ("sim-lf-01", "IF-LF-NB-03"),
        ("sim-lf-02", "IF-ERP-SD-01"),
        ("sim-cpi-01", "IF-CPI-SD-01"),
        ("sim-msb-01", "IF-MSB-SD-01"),
    ),
    METER: (("sim-lf-02", "IF-ERP-MW-01"), ("sim-lf-02", "IF-ERP-MW-02"), ("sim-msb-01", "IF-MSB-MW-01")),
}
HTTP = {
    "MISSING_MALO_ID": 422,
    "MAPPING_FIELD_INVALID": 422,
    "MAPPING_CODE_UNKNOWN": 422,
    "PARTNER_ENDPOINT_UNAVAILABLE": 503,
    "PARTNER_TIMEOUT": 504,
    "CERTIFICATE_EXPIRED": 403,
    "UNKNOWN_CAUSE": 500,
}
# What the scripted operator did with the first five (older) cases of each code.
HISTORY = ("CLOSED", "CLOSED", "RESOLVED", "IN_PROGRESS", "ACKNOWLEDGED")
RECOVERED = 2  # the first two of them recovered


class Generator:
    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.next_number = 1000
        self.scenarios = quick_scenarios()

    def case(self, process_type: str, route: tuple[str, str] | None = None) -> Case:
        self.next_number += 1
        source, interface = route or self.rng.choice(ROUTES[process_type])
        role = "MSB" if process_type == METER or interface == "IF-MSB-SD-01" else "NB"
        partner = f"{role}-{self.rng.randint(1, 4 if role == 'MSB' else 10):03d}"
        return Case(
            f"{self.next_number:05d}",
            process_type,
            source=source,
            interface=interface,
            partner=partner,
            supplier=f"LF-{self.rng.randint(1, 20):03d}",
        )

    def when(self, index: int) -> datetime:
        """The first five cases of a code are older and already handled, the others are recent."""
        if index < len(HISTORY):
            start, end = datetime(2026, 1, 5, 6, tzinfo=UTC), datetime(2026, 1, 13, 18, tzinfo=UTC)
        else:
            start, end = datetime(2026, 1, 14, 12, 30, tzinfo=UTC), datetime(2026, 1, 15, 7, tzinfo=UTC)
        span = int((end - start).total_seconds() // 60)
        return start + minutes(self.rng.randint(0, span))

    # --- healthy building blocks -------------------------------------------------------------

    def request(self, case: Case, at: datetime, step: str, op: str, msg: str, **extra: Any) -> None:
        if self.rng.random() < 0.3:
            case.add(at - timedelta(seconds=20), step, op, msg=msg, tech="PROCESSING", **extra)
        case.add(at, step, op, msg=msg, http_status=200, **extra)

    def ident(self, case: Case, at: datetime) -> datetime:
        self.request(case, at, "MALO_IDENT_REQUEST", "ID", case.message("01"), malo_id_present=False)
        done = at + minutes(self.rng.randint(1, 8))
        case.add(
            done,
            "MALO_IDENT_RESPONSE",
            "ID",
            msg=case.message("02"),
            inbound=True,
            http_status=200,
            business_outcome="IDENTIFIED",
            malo_id_present=True,
        )
        return done

    def supply_start(self, case: Case, at: datetime, suffix: str = "03") -> None:
        self.request(case, at, "LIEFERBEGINN_SUBMIT", "LB", case.message(suffix), malo_id_present=True)
        case.add(
            at + minutes(self.rng.randint(1, 8)),
            "LIEFERBEGINN_CONFIRM",
            "LB",
            msg=case.message(f"{suffix}R"),
            inbound=True,
            http_status=200,
            business_outcome="ACCEPTED",
        )

    def master(self, case: Case, at: datetime, suffix: str = "01") -> None:
        self.request(case, at, "STAMMDATEN_SUBMIT", "SD", case.message(suffix))
        case.add(
            at + minutes(self.rng.randint(1, 8)),
            "STAMMDATEN_CONFIRM",
            "SD",
            msg=case.message(f"{suffix}R"),
            inbound=True,
            http_status=200,
            business_outcome="ACCEPTED",
        )

    def healthy(self, case: Case, at: datetime, packets: int = 1) -> None:
        if case.process_type == IDENT:
            self.ident(case, at)
        elif case.process_type == SWITCH:
            self.supply_start(case, self.ident(case, at) + minutes(2))
        elif case.process_type == MASTER:
            self.master(case, at)
        else:
            for packet in range(packets):
                _meter(case, at + minutes(15 * packet), f"MW{packet + 1}")

    # --- problem scenarios -------------------------------------------------------------------

    def event_problem(self, code: str, index: int) -> Scenario:
        process_type, priority = EVENT_CODES[code]
        case, at = self.case(process_type), self.when(index)
        recovered = index < RECOVERED and code not in REJECTIONS
        failed_at, occurrences, retry = self._fail(case, code, at)
        if recovered:
            retry(failed_at + minutes(30))
        status = "COMPLETED" if recovered else "REJECTED" if code in REJECTIONS else "BLOCKED"
        return self._handled(case, code, index, status, failed_at, priority, recovered, occurrences)

    def _fail(self, case: Case, code: str, at: datetime) -> tuple[datetime, int, Callable[[datetime], None]]:
        error: dict[str, Any] = {"error_code": code, "error": f"Simulated failure {code}"}
        if code == "UNKNOWN_CAUSE":
            error["error_code"] = f"E-9{self.rng.randint(100, 999)}"
        if case.process_type == METER:
            _meter(case, at, "MW1", failure=None if code == "MISSING_MELO_ID" else code)
            if code == "MISSING_MELO_ID":
                received, _ = case.deliveries[1], case.deliveries.pop()
                received.event.update(
                    technical_status="FAILED",
                    http_status=422,
                    melo_id_present=False,
                    business_outcome="VALIDATION_REJECTED",
                    **error,
                )
            failed_at = datetime.fromisoformat(case.deliveries[-1].event["occurred_at"])

            def reprocess(when: datetime) -> None:
                case.add(
                    when,
                    "MESSWERT_PROCESSED",
                    "MW1",
                    msg=case.message("MW1-09"),
                    inbound=True,
                    business_outcome="PROCESSED",
                    attempt_no=2,
                )

            return failed_at, 1, reprocess
        if code in ("MALO_AMBIGUOUS", "MALO_NOT_FOUND"):
            self.request(case, at, "MALO_IDENT_REQUEST", "ID", case.message("01"), malo_id_present=False)
            failed_at = at + minutes(4)
            case.add(
                failed_at,
                "MALO_IDENT_RESPONSE",
                "ID",
                msg=case.message("02"),
                inbound=True,
                http_status=200,
                business_outcome=code.removeprefix("MALO_"),
                malo_id_present=False,
            )

            def ask_again(when: datetime) -> None:
                case.add(
                    when,
                    "MALO_IDENT_REQUEST",
                    "ID",
                    msg=case.message("03"),
                    http_status=200,
                    malo_id_present=False,
                    message_version=2,
                )
                case.add(
                    when + minutes(5),
                    "MALO_IDENT_RESPONSE",
                    "ID",
                    msg=case.message("04"),
                    inbound=True,
                    http_status=200,
                    business_outcome="IDENTIFIED",
                    malo_id_present=True,
                )

            return failed_at, 1, ask_again
        if code in REJECTIONS:
            step, op = REJECTIONS[code]
            if case.process_type == SWITCH:
                at = self.ident(case, at) + minutes(2)
                self.request(case, at, "LIEFERBEGINN_SUBMIT", op, case.message("03"), malo_id_present=True)
            else:
                self.request(case, at, "STAMMDATEN_SUBMIT", op, case.message("03"))
            failed_at = at + minutes(6)
            case.add(
                failed_at,
                step,
                op,
                msg=case.message("04"),
                inbound=True,
                http_status=200,
                business_outcome="REJECTED",
                **error,
            )
            return failed_at, 1, lambda when: None

        # The request itself fails; the source system may have repeated it on its own.
        attempts = self.rng.randint(1, 4)
        extra: dict[str, Any] = {"business_outcome": "VALIDATION_REJECTED"} if HTTP[code] == 422 else {}
        if case.process_type == SWITCH:
            at = self.ident(case, at) + minutes(1)
            step, op, again = "LIEFERBEGINN_SUBMIT", "LB", self.supply_start
            extra["malo_id_present"] = code != "MISSING_MALO_ID"
        else:
            step, op, again = "STAMMDATEN_SUBMIT", "SD", self.master
        for attempt in range(1, attempts + 1):
            failed_at = at + minutes(attempt)
            case.add(
                failed_at,
                step,
                op,
                msg=case.message(f"F{attempt}"),
                tech="FAILED",
                http_status=HTTP[code],
                attempt_no=attempt,
                **error,
                **extra,
            )
        return failed_at, attempts, lambda when: again(case, when, "20")

    def overdue(self, code: str, index: int) -> Scenario:
        case, at = self.case(OVERDUE_CODES[code]), self.when(index)
        recovered = index < RECOVERED
        late = at + minutes(25)
        if code == "METER_DATA_MISSING":
            case.add(at, "MESSWERT_EXPECTED", "MW1", inbound=True)
            if recovered:
                case.add(
                    late,
                    "MESSWERT_RECEIVED",
                    "MW1",
                    msg=case.message("01"),
                    inbound=True,
                    http_status=200,
                    melo_id_present=True,
                )
                case.add(
                    late + minutes(2),
                    "MESSWERT_PROCESSED",
                    "MW1",
                    msg=case.message("02"),
                    inbound=True,
                    business_outcome="PROCESSED",
                )
        else:
            step, op = {
                IDENT: ("MALO_IDENT", "ID"),
                SWITCH: ("LIEFERBEGINN", "LB"),
                MASTER: ("STAMMDATEN", "SD"),
            }[case.process_type]
            if case.process_type == SWITCH:
                at = self.ident(case, at) + minutes(1)
                late = at + minutes(25)
            suffix = ("REQUEST", "RESPONSE") if step == "MALO_IDENT" else ("SUBMIT", "CONFIRM")
            flag = {"malo_id_present": step == "LIEFERBEGINN"} if step != "STAMMDATEN" else {}
            self.request(case, at, f"{step}_{suffix[0]}", op, case.message("11"), **flag)
            if recovered:
                positive = "IDENTIFIED" if step == "MALO_IDENT" else "ACCEPTED"
                known: dict[str, Any] = {"malo_id_present": True} if step == "MALO_IDENT" else {}
                case.add(
                    late,
                    f"{step}_{suffix[1]}",
                    op,
                    msg=case.message("12"),
                    inbound=True,
                    http_status=200,
                    business_outcome=positive,
                    **known,
                )
        status = "COMPLETED" if recovered else "WAITING_FOR_REPLY"
        # Without a reply the wait exceeds the 60-minute escalation threshold, a late one after 25 does not.
        priority = "MITTEL" if recovered else "HOCH"
        return self._handled(case, code, index, status, at + minutes(15), priority, recovered, 1)

    def _handled(
        self,
        case: Case,
        code: str,
        index: int,
        status: str,
        failed_at: datetime,
        priority: str,
        recovered: bool,
        occurrences: int,
    ) -> Scenario:
        target = HISTORY[index] if index < len(HISTORY) else "OPEN"
        scenario = Scenario(
            id=f"{code}-{index + 1:02d}",
            title_de=code,
            code=code,
            deliveries=case.deliveries,
            processes={case.process_id: status},
            incidents=[
                ExpectedIncident(
                    code,
                    status=target,
                    recovered=recovered,
                    occurrences=occurrences,
                    priority=priority,
                    process_id=case.process_id,
                )
            ],
        )
        if target != "OPEN":
            kind = None
            if target == "CLOSED" and not recovered:
                kind = "CLOSED_WITHOUT_RECOVERY"
            assigned = failed_at + minutes(self.rng.randint(5, 90))
            scenario.actions = [
                handle(case.process_id, code, target, assigned, "Ursache geklärt und dokumentiert.", kind)
            ]
        return scenario

    def special(self, code: str, index: int) -> Scenario:
        at = self.when(index + len(HISTORY))
        if code == "REPLY_UNMATCHED":
            case = self.case(SWITCH)
            event = case.add(
                at,
                "LIEFERBEGINN_CONFIRM",
                "LB",
                msg=case.message("01"),
                inbound=True,
                http_status=200,
                business_outcome="ACCEPTED",
            )
            for key in ("process_id", "operation_id", "correlation_id"):
                del event[key]
            return Scenario(
                f"{code}-{index + 1:02d}", code, code, case.deliveries, unassigned=[event["event_id"]]
            )
        if code in ("COLLECT_UNAUTHORIZED", "COLLECT_UNAVAILABLE"):
            # Waits that were already overdue when visibility was lost: nobody can tell what happened.
            blind_since = datetime(2026, 1, 15, 7, 0, tzinfo=UTC) + minutes(self.rng.randint(0, 100))
            if code == "COLLECT_UNAUTHORIZED":
                case = self.case(METER, ("sim-msb-02", "IF-MSB-MW-02"))
                case.add(blind_since, "MESSWERT_EXPECTED", "MW1", inbound=True)
            else:
                route = self.rng.choice((("sim-nb-02", "IF-NB-SD-02"), ("sim-nb-02", "IF-NB-ID-02")))
                case = self.case(MASTER if route[1] == "IF-NB-SD-02" else IDENT, route)
                step = "STAMMDATEN_SUBMIT" if case.process_type == MASTER else "MALO_IDENT_REQUEST"
                self.request(case, blind_since, step, "OP", case.message("01"))
            return Scenario(
                f"{code}-{index + 1:02d}", code, code, case.deliveries, processes={case.process_id: "UNKNOWN"}
            )
        case = self.case(self.rng.choice((IDENT, MASTER)))
        self.healthy(case, at)
        last = case.deliveries[-1]
        scenario = Scenario(
            f"{code}-{index + 1:02d}", code, code, case.deliveries, processes={case.process_id: "COMPLETED"}
        )
        if code == "DUPLICATE_DELIVERY":
            case.deliveries.append(Delivery(last.source, last.available_at + minutes(10), dict(last.event)))
            scenario.redelivered = [last.event["event_id"]]
        else:
            changed = {**last.event, "business_outcome": "UNKNOWN", "http_status": 202}
            case.deliveries.append(Delivery(last.source, last.available_at + minutes(10), changed))
            scenario.quarantined = [last.event["event_id"]]
            scenario.incidents = [ExpectedIncident(code, process_id=case.process_id)]
        return scenario

    # --- assembly ------------------------------------------------------------------------------

    def build(self) -> list[Scenario]:
        present = [s.code for s in self.scenarios if s.code]
        for code in ALL_CODES:
            offset = present.count(code)
            for index in range(offset, PER_CODE):
                if code in EVENT_CODES:
                    self.scenarios.append(self.event_problem(code, index - offset))
                elif code in OVERDUE_CODES:
                    self.scenarios.append(self.overdue(code, index - offset))
                else:
                    self.scenarios.append(self.special(code, index))
        self._merge_source_outages()
        self._fill_with_healthy_processes()
        return self.scenarios

    def _merge_source_outages(self) -> None:
        """Fourteen blind processes per source are one outage, not fourteen incidents."""
        for scenario in self.scenarios:
            for incident in scenario.incidents:
                if incident.code == "COLLECT_UNAUTHORIZED":
                    incident.affected = PER_CODE
        first = next(s for s in self.scenarios if s.code == "COLLECT_UNAVAILABLE")
        first.incidents = [
            ExpectedIncident("COLLECT_UNAVAILABLE", priority="HOCH", source_id="sim-nb-02", affected=PER_CODE)
        ]

    def _fill_with_healthy_processes(self) -> None:
        missing = PROCESSES - sum(len(s.processes) for s in self.scenarios)
        budget = MESSAGES - count_messages(self.scenarios)
        kinds = [
            self.rng.choices((SWITCH, IDENT, MASTER, METER), (35, 15, 15, 35))[0] for _ in range(missing)
        ]
        fixed = {SWITCH: 4, IDENT: 2, MASTER: 2, METER: 2}
        spare = budget - sum(fixed[kind] for kind in kinds)
        meters = [i for i, kind in enumerate(kinds) if kind == METER]
        packets = dict.fromkeys(meters, 1)
        for _ in range(spare // 2):
            packets[self.rng.choice(meters)] += 1
        odd = spare % 2 == 1
        window = (datetime(2026, 1, 1, 6, tzinfo=UTC), datetime(2026, 1, 15, 2, tzinfo=UTC))
        span = int((window[1] - window[0]).total_seconds() // 60)
        for position, kind in enumerate(kinds):
            case = self.case(kind)
            at = window[0] + minutes(self.rng.randint(0, span))
            if odd and kind == MASTER:
                # A transient repeat inside the source system: one more message, no incident.
                case.add(
                    at - minutes(2),
                    "STAMMDATEN_SUBMIT",
                    "SD",
                    msg=case.message("00"),
                    tech="RETRY",
                    http_status=503,
                    attempt_no=1,
                )
                odd = False
            self.healthy(case, at, packets.get(position, 1))
            self.scenarios.append(
                Scenario(
                    f"OK-{case.number}",
                    "Ohne Befund",
                    None,
                    case.deliveries,
                    processes={case.process_id: "COMPLETED"},
                )
            )


REJECTIONS = {
    "SUPPLY_START_REJECTED": ("LIEFERBEGINN_CONFIRM", "LB"),
    "MASTER_DATA_REJECTED": ("STAMMDATEN_CONFIRM", "SD"),
}


def count_messages(scenarios: list[Scenario]) -> int:
    return len(
        {
            (d.source, d.event["message_id"])
            for s in scenarios
            for d in s.deliveries
            if d.event.get("message_id")
        }
    )


def full_scenarios(seed: int) -> list[Scenario]:
    return Generator(seed).build()
