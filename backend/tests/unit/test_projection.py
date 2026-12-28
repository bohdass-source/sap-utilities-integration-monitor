"""Pure rules: statuses, evidence, deadlines and order of arrival. No database, no clock."""

import random
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.domain.enums import BusinessOutcome as Out
from app.domain.enums import BusinessStatus, DeadlineState, ProcessType
from app.domain.enums import TechnicalStatus as Tech
from app.domain.projection import Obs, Policy, ProcessView, project

T0 = datetime(2026, 1, 15, 9, 0, tzinfo=UTC)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def obs(event_id: str, step: str, minute: float, op: str | None = "ID", **fields: object) -> Obs:
    values: dict[str, object] = {"technical_status": Tech.COMPLETED, "operation_id": op, **fields}
    return Obs(event_id=event_id, step=step, occurred_at=at(minute), **values)  # type: ignore[arg-type]


def run(
    events: list[Obs],
    now: float = 60,
    seen: float | None = None,
    kind: ProcessType = ProcessType.SUPPLIER_SWITCH,
) -> ProcessView:
    return project(
        kind,
        events,
        now=at(now),
        observed_until=at(now if seen is None else seen),
        policy_at=lambda _: Policy(),
    )


REQUEST = obs("E1", "MALO_IDENT_REQUEST", 0, malo_id_present=False)
REPLY = obs("E2", "MALO_IDENT_RESPONSE", 3, business_outcome=Out.IDENTIFIED, malo_id_present=True)


def rejected(event_id: str, minute: float, attempt: int, **fields: object) -> Obs:
    values: dict[str, object] = {
        "technical_status": Tech.FAILED,
        "business_outcome": Out.VALIDATION_REJECTED,
        "http_status": 422,
        "error_code": "MISSING_MALO_ID",
        "malo_id_present": False,
        "attempt_no": attempt,
        **fields,
    }
    return obs(event_id, "LIEFERBEGINN_SUBMIT", minute, "LB", **values)


MAIN = [REQUEST, REPLY, *(rejected(f"E{2 + n}", 3 + n, n) for n in range(1, 5))]


def codes(view: ProcessView) -> list[str]:
    return [finding.code for finding in view.findings]


def test_first_identification_request_without_malo_is_no_error() -> None:
    view = run([REQUEST], now=1)
    assert codes(view) == []
    assert view.business_status is BusinessStatus.WAITING_FOR_REPLY


def test_missing_malo_in_follow_up_blocks_with_one_finding_and_three_retries() -> None:
    view = run(MAIN, now=15)
    assert view.business_status is BusinessStatus.BLOCKED
    assert view.technical_status is Tech.FAILED
    [finding] = view.findings
    assert finding.code == "MISSING_MALO_ID"
    assert len(finding.occurrences) == 4
    assert finding.source_retry_count == 3
    assert finding.evidence_ids == ("E2", "E3", "E6")


def test_reported_missing_malo_on_a_step_that_does_not_need_it_stays_unexplained() -> None:
    failed = obs(
        "E1",
        "MALO_IDENT_REQUEST",
        0,
        technical_status=Tech.FAILED,
        error_code="MISSING_MALO_ID",
        malo_id_present=False,
    )
    assert codes(run([failed])) == ["UNKNOWN_CAUSE"]


def test_unreported_malo_field_is_not_treated_as_missing() -> None:
    submit = obs("E3", "LIEFERBEGINN_SUBMIT", 4, "LB", malo_id_present=None)
    assert codes(run([REQUEST, REPLY, submit], now=5)) == []


def test_technical_success_of_the_correction_does_not_complete_the_process() -> None:
    corrected = obs(
        "E8", "LIEFERBEGINN_SUBMIT", 16, "LB", malo_id_present=True, http_status=200, attempt_no=1
    )
    view = run([*MAIN, corrected], now=17)
    assert view.technical_status is Tech.COMPLETED
    assert view.business_status is BusinessStatus.WAITING_FOR_REPLY
    assert (view.last_http_status, view.last_error_code) == (200, None), "the old error is history"
    [finding] = view.findings
    assert finding.correction_event_id == "E8"
    assert finding.recovered_at is None

    confirmed = obs("E9", "LIEFERBEGINN_CONFIRM", 18, "LB", business_outcome=Out.ACCEPTED)
    view = run([*MAIN, corrected, confirmed], now=19)
    assert view.business_status is BusinessStatus.COMPLETED
    assert view.findings[0].recovery_event_id == "E9"
    assert view.last_error_code is None


def test_business_rejection_over_a_successful_channel() -> None:
    view = run(
        [
            obs("E1", "STAMMDATEN_SUBMIT", 0, "SD"),
            obs(
                "E2",
                "STAMMDATEN_CONFIRM",
                6,
                "SD",
                business_outcome=Out.REJECTED,
                error_code="MASTER_DATA_REJECTED",
                http_status=200,
            ),
        ],
        kind=ProcessType.MASTER_DATA,
    )
    assert view.technical_status is Tech.COMPLETED
    assert view.business_status is BusinessStatus.REJECTED
    assert codes(view) == ["MASTER_DATA_REJECTED"]


@pytest.mark.parametrize("seed", range(20))
def test_order_of_arrival_does_not_change_the_result(seed: int) -> None:
    shuffled = MAIN[:]
    random.Random(seed).shuffle(shuffled)
    assert run(shuffled, now=15) == run(MAIN, now=15)


def test_older_event_that_arrives_late_does_not_replace_a_newer_state() -> None:
    late_copy = obs("E0", "MALO_IDENT_REQUEST", 0, technical_status=Tech.PROCESSING)
    view = run([REPLY, REQUEST, late_copy], kind=ProcessType.MALO_IDENT)
    assert view.business_status is BusinessStatus.COMPLETED
    assert view.technical_status is Tech.COMPLETED


def test_contradiction_without_order_needs_a_person() -> None:
    twins = [
        obs("A", "MALO_IDENT_REQUEST", 0, message_id="M1", technical_status=Tech.COMPLETED),
        obs("B", "MALO_IDENT_REQUEST", 0, message_id="M1", technical_status=Tech.FAILED),
    ]
    assert run(twins).needs_review
    versioned = [
        obs("A", "MALO_IDENT_REQUEST", 0, message_id="M1", source_version=1),
        obs(
            "B", "MALO_IDENT_REQUEST", 0, message_id="M1", source_version=2, technical_status=Tech.PROCESSING
        ),
    ]
    assert not run(versioned).needs_review


IDENTIFIED: dict[str, Any] = {"business_outcome": Out.IDENTIFIED, "malo_id_present": True}


@pytest.mark.parametrize(
    "events",
    [
        [  # the log notes the delivery of the request after the reply
            obs("E1", "MALO_IDENT_REQUEST", 0, technical_status=Tech.PROCESSING),
            obs("E2", "MALO_IDENT_RESPONSE", 3, **IDENTIFIED),
            obs("E3", "MALO_IDENT_REQUEST", 4),
        ],
        [  # both in the same second
            obs("E1", "MALO_IDENT_REQUEST", 3, attempt_no=1),
            obs("E2", "MALO_IDENT_RESPONSE", 3, **IDENTIFIED),
        ],
    ],
)
def test_reply_before_the_delivery_status_is_an_answer(events: list[Obs]) -> None:
    view = run(events, now=70, kind=ProcessType.MALO_IDENT)
    assert view.findings == []
    assert view.waiting_since is None
    assert [d.state for d in view.deadlines] == [DeadlineState.MET]
    assert view.business_status is BusinessStatus.COMPLETED


def test_meter_data_before_the_expected_time_is_an_answer() -> None:
    view = run(
        [
            obs("A", "MESSWERT_RECEIVED", 0, "M", melo_id_present=True),
            obs("C", "MESSWERT_EXPECTED", 5, "M"),
        ],
        now=70,
        kind=ProcessType.METER_DATA,
    )
    assert codes(view) == []
    assert view.waiting_since is None


@pytest.mark.parametrize(
    ("second_message", "status"),
    [("M1", BusinessStatus.REJECTED), ("M9", BusinessStatus.WAITING_FOR_REPLY)],
)
def test_delivery_status_after_a_refusal_is_no_correction(
    second_message: str, status: BusinessStatus
) -> None:
    """The same message only reports its delivery. A different message is a corrected request."""
    view = run(
        [
            obs("E1", "STAMMDATEN_SUBMIT", 0, message_id="M1", technical_status=Tech.PROCESSING),
            obs("E2", "STAMMDATEN_CONFIRM", 3, message_id="M2", business_outcome=Out.REJECTED),
            obs("E3", "STAMMDATEN_SUBMIT", 4, message_id=second_message),
        ],
        now=6,
        kind=ProcessType.MASTER_DATA,
    )
    assert view.business_status is status


def test_a_proven_breach_survives_a_failed_repeat() -> None:
    repeat = obs("E2", "MALO_IDENT_REQUEST", 20, technical_status=Tech.FAILED, http_status=503)
    view = run([REQUEST, repeat], now=21, kind=ProcessType.MALO_IDENT)
    assert codes(view) == ["PARTNER_ENDPOINT_UNAVAILABLE", "REPLY_MISSING_IDENT"]
    assert view.findings[1].recovered_at is None
    [deadline] = view.deadlines
    assert (deadline.state, deadline.breached_at) == (DeadlineState.CANCELLED, at(15))
    assert not run([REQUEST, repeat], now=90, kind=ProcessType.MALO_IDENT).findings[1].escalated

    again = obs("E3", "MALO_IDENT_REQUEST", 30)
    answer = obs("E4", "MALO_IDENT_RESPONSE", 33, **IDENTIFIED)
    view = run([REQUEST, repeat, again, answer], now=40, kind=ProcessType.MALO_IDENT)
    assert [f.recovery_event_id for f in view.findings] == ["E4", "E4"]
    assert view.business_status is BusinessStatus.COMPLETED


def test_a_replaced_wait_without_breach_raises_nothing() -> None:
    repeat = obs("E2", "MALO_IDENT_REQUEST", 9, technical_status=Tech.FAILED, http_status=503)
    view = run([REQUEST, repeat], now=60, kind=ProcessType.MALO_IDENT)
    assert codes(view) == ["PARTNER_ENDPOINT_UNAVAILABLE"]
    assert [(d.state, d.breached_at) for d in view.deadlines] == [(DeadlineState.CANCELLED, None)]


def test_two_breaches_of_one_operation_are_one_finding() -> None:
    view = run(
        [
            REQUEST,
            obs("E2", "MALO_IDENT_RESPONSE", 20, business_outcome=Out.AMBIGUOUS),
            obs("E3", "MALO_IDENT_REQUEST", 30),
        ],
        now=46,
        kind=ProcessType.MALO_IDENT,
    )
    [overdue] = [f for f in view.findings if f.code == "REPLY_MISSING_IDENT"]
    assert [o.key for o in overdue.occurrences] == ["deadline:E1", "deadline:E3"]
    assert overdue.recovered_at is None, "the second reply is still missing"


@pytest.mark.parametrize("op", ["NB-OP-77", None])
def test_reply_with_a_foreign_or_missing_operation_id_answers_the_only_request(op: str | None) -> None:
    view = run([REQUEST, obs("E2", "MALO_IDENT_RESPONSE", 3, op, **IDENTIFIED)], kind=ProcessType.MALO_IDENT)
    assert view.business_status is BusinessStatus.COMPLETED
    assert [o.operation_id for o in view.operations] == ["ID"]


def test_reply_stays_on_its_own_when_two_requests_ask_for_it() -> None:
    other = obs("E3", "MALO_IDENT_REQUEST", 1, "ID2")
    foreign = obs("E2", "MALO_IDENT_RESPONSE", 3, "NB-OP-77", **IDENTIFIED)
    view = run([REQUEST, other, foreign], now=5, kind=ProcessType.MALO_IDENT)
    assert view.business_status is BusinessStatus.WAITING_FOR_REPLY


@pytest.mark.parametrize("op", [None, "ONE"])
def test_every_request_is_monitored_even_without_separate_operation_ids(op: str | None) -> None:
    events = [
        obs("E1", "MALO_IDENT_REQUEST", 0, op),
        obs("E2", "MALO_IDENT_RESPONSE", 3, op, **IDENTIFIED),
        obs("E3", "LIEFERBEGINN_SUBMIT", 4, op, malo_id_present=True),
    ]
    view = run(events, now=600)
    assert codes(view) == ["REPLY_MISSING_SUPPLY_START"]
    assert view.business_status is BusinessStatus.WAITING_FOR_REPLY
    [operation] = view.operations
    assert operation.state is BusinessStatus.WAITING_FOR_REPLY

    confirmed = obs("E4", "LIEFERBEGINN_CONFIRM", 9, op, business_outcome=Out.ACCEPTED)
    assert run([*events, confirmed]).business_status is BusinessStatus.COMPLETED


def test_reply_in_progress_does_not_stop_the_deadline() -> None:
    started = obs("E2", "MALO_IDENT_RESPONSE", 3, technical_status=Tech.PROCESSING)
    view = run([REQUEST, started], now=600, kind=ProcessType.MALO_IDENT)
    assert codes(view) == ["REPLY_MISSING_IDENT"]
    assert view.business_status is BusinessStatus.WAITING_FOR_REPLY


@pytest.mark.parametrize("outcome", [None, Out.UNKNOWN])
def test_received_reply_without_a_reported_result_is_unknown_and_not_missing(outcome: Out | None) -> None:
    received = obs("E2", "MALO_IDENT_RESPONSE", 3, business_outcome=outcome)
    view = run([REQUEST, received], now=600, kind=ProcessType.MALO_IDENT)
    assert codes(view) == []
    assert view.business_status is BusinessStatus.UNKNOWN
    assert view.waiting_since is None

    answer = obs("E3", "MALO_IDENT_RESPONSE", 40, **IDENTIFIED)
    view = run([REQUEST, received, answer], now=600, kind=ProcessType.MALO_IDENT)
    assert view.deadlines[0].state is DeadlineState.MET_LATE
    assert view.business_status is BusinessStatus.COMPLETED


@pytest.mark.parametrize(("yes", "no"), [("E2", "E3"), ("E3", "E2")])
def test_contradictory_decisions_need_a_person(yes: str, no: str) -> None:
    events = [
        obs("E1", "STAMMDATEN_SUBMIT", 0),
        obs(yes, "STAMMDATEN_CONFIRM", 3, message_id="M", business_outcome=Out.ACCEPTED),
        obs(no, "STAMMDATEN_CONFIRM", 3, message_id="M", business_outcome=Out.REJECTED),
    ]
    view = run(events, kind=ProcessType.MASTER_DATA)
    assert view.needs_review
    assert view.business_status is BusinessStatus.UNKNOWN
    assert codes(view) == []
    silent = obs(no, "STAMMDATEN_CONFIRM", 3, message_id="M")
    assert not run([*events[:2], silent], kind=ProcessType.MASTER_DATA).needs_review


def test_a_different_later_failure_keeps_the_documented_recovery() -> None:
    def processed(event_id: str, minute: float, code: str | None) -> Obs:
        fields: dict[str, object] = {"business_outcome": Out.PROCESSED}
        if code:
            fields = {
                "technical_status": Tech.FAILED,
                "business_outcome": Out.PROCESSING_ERROR,
                "error_code": code,
            }
        return obs(event_id, "MESSWERT_PROCESSED", minute, "M", **fields)

    view = run(
        [
            processed("E1", 0, "METER_PLAUSIBILITY_FAILED"),
            processed("E2", 50, None),
            processed("E3", 80, "METER_DEVICE_UNKNOWN"),
        ],
        now=90,
        kind=ProcessType.METER_DATA,
    )
    assert {f.code: f.recovery_event_id for f in view.findings} == {
        "METER_PLAUSIBILITY_FAILED": "E2",
        "METER_DEVICE_UNKNOWN": None,
    }
    assert view.business_status is BusinessStatus.BLOCKED


# --- deadlines: warning after 10, breach after 15, escalation after 60 minutes ---------------------


@pytest.mark.parametrize(
    ("now", "seen", "state"),
    [
        (9.99, 9.99, DeadlineState.RUNNING),
        (10, 10, DeadlineState.WARNING),
        (14.99, 14.99, DeadlineState.WARNING),
        (15, 15, DeadlineState.BREACHED),
        (15, 14.99, DeadlineState.OBSERVATION_GAP),
        (500, 5, DeadlineState.OBSERVATION_GAP),
    ],
)
def test_waiting_states(now: float, seen: float, state: DeadlineState) -> None:
    view = run([REQUEST], now=now, seen=seen, kind=ProcessType.MALO_IDENT)
    assert view.deadlines[0].state is state
    assert codes(view) == (["REPLY_MISSING_IDENT"] if state is DeadlineState.BREACHED else [])


def test_lost_visibility_makes_the_process_unknown_instead_of_overdue() -> None:
    view = run([REQUEST], now=60, seen=5, kind=ProcessType.MALO_IDENT)
    assert view.business_status is BusinessStatus.UNKNOWN


@pytest.mark.parametrize(
    ("reply_at", "state"),
    [(14.99, DeadlineState.MET), (15, DeadlineState.MET), (15.01, DeadlineState.MET_LATE)],
)
def test_reply_around_the_deadline(reply_at: float, state: DeadlineState) -> None:
    reply = obs("E2", "MALO_IDENT_RESPONSE", reply_at, business_outcome=Out.IDENTIFIED, malo_id_present=True)
    view = run([REQUEST, reply], kind=ProcessType.MALO_IDENT)
    [deadline] = view.deadlines
    assert deadline.state is state
    assert view.business_status is BusinessStatus.COMPLETED
    if state is DeadlineState.MET_LATE:
        [finding] = view.findings
        assert deadline.breached_at == at(15)
        assert finding.recovered_at == at(reply_at)
        assert not finding.escalated


def test_escalation_after_one_hour() -> None:
    assert not run([REQUEST], now=59, kind=ProcessType.MALO_IDENT).findings[0].escalated
    assert run([REQUEST], now=60, kind=ProcessType.MALO_IDENT).findings[0].escalated


def test_repeated_status_of_a_request_does_not_restart_the_wait() -> None:
    again = obs("E1b", "MALO_IDENT_REQUEST", 9)
    view = run([REQUEST, again], now=16, kind=ProcessType.MALO_IDENT)
    assert view.deadlines[0].started_at == T0
    assert codes(view) == ["REPLY_MISSING_IDENT"]


def test_duration_is_elapsed_time_across_the_clock_change() -> None:
    """29 March 2026: Berlin jumps from 02:00 to 03:00. Fifteen minutes stay fifteen minutes."""
    start = datetime(2026, 3, 29, 0, 50, tzinfo=UTC)  # 01:50 CET
    event = Obs("E1", "MALO_IDENT_REQUEST", start, Tech.COMPLETED, operation_id="ID")
    now = datetime(2026, 3, 29, 1, 5, tzinfo=UTC)  # 03:05 CEST
    view = project(ProcessType.MALO_IDENT, [event], now=now, observed_until=now, policy_at=lambda _: Policy())
    assert view.deadlines[0].breached_at == now


@pytest.mark.parametrize("first", [None, Tech.PROCESSING, Tech.RETRY])
def test_correction_with_an_interim_status_is_monitored(first: Tech | None) -> None:
    events = [
        obs("E1", "STAMMDATEN_SUBMIT", 0, "S", message_id="M1"),
        obs("E2", "STAMMDATEN_CONFIRM", 5, "S", message_id="R1", business_outcome=Out.REJECTED),
        obs("E4", "STAMMDATEN_SUBMIT", 21, "S", message_id="M2"),
    ]
    if first:
        events.append(obs("E3", "STAMMDATEN_SUBMIT", 20, "S", message_id="M2", technical_status=first))
    view = run(events, kind=ProcessType.MASTER_DATA)
    assert {d.start_event_id: d.state for d in view.deadlines} == {
        "E1": DeadlineState.MET,
        "E4": DeadlineState.BREACHED,
    }
    refusal = next(f for f in view.findings if f.code == "MASTER_DATA_REJECTED")
    assert refusal.correction_event_id == "E4"
    assert view.business_status == BusinessStatus.WAITING_FOR_REPLY


@pytest.mark.parametrize("own", [("NB-1", "NB-2"), (None, None)])
def test_later_request_does_not_take_a_reply_away(own: tuple[str | None, str | None]) -> None:
    events = [
        obs("E1", "STAMMDATEN_SUBMIT", 0, "OP1"),
        obs("R1", "STAMMDATEN_CONFIRM", 5, own[0], business_outcome=Out.REJECTED),
        obs("E2", "STAMMDATEN_SUBMIT", 30, "OP2"),
        obs("R2", "STAMMDATEN_CONFIRM", 35, own[1], business_outcome=Out.ACCEPTED),
    ]
    for known in (2, 3, 4):
        view = run(events[:known], now=35, kind=ProcessType.MASTER_DATA)
        [refusal] = view.findings
        assert (refusal.code, refusal.operation_id) == ("MASTER_DATA_REJECTED", "OP1")
        assert view.deadlines[0].state == DeadlineState.MET
    assert [d.state for d in view.deadlines] == [DeadlineState.MET, DeadlineState.MET]


def test_reply_does_not_answer_a_request_that_never_arrived() -> None:
    view = run(
        [
            obs("E1", "STAMMDATEN_SUBMIT", 0, "OP1", technical_status=Tech.FAILED, http_status=503),
            obs("E2", "STAMMDATEN_SUBMIT", 10, "OP2"),
            obs("R", "STAMMDATEN_CONFIRM", 15, "NB-1", business_outcome=Out.ACCEPTED),
        ],
        kind=ProcessType.MASTER_DATA,
    )
    assert [d.state for d in view.deadlines] == [DeadlineState.MET]


def test_repeated_status_after_an_early_refusal_is_no_correction() -> None:
    events = [
        obs("R", "STAMMDATEN_CONFIRM", 5, "S", message_id="R1", business_outcome=Out.REJECTED),
        obs("E1", "STAMMDATEN_SUBMIT", 6, "S", message_id="M1", source_version=1),
        obs("E1b", "STAMMDATEN_SUBMIT", 7, "S", message_id="M1", source_version=2),
    ]
    view = run(events, kind=ProcessType.MASTER_DATA)
    assert view.business_status is BusinessStatus.REJECTED
    assert [d.state for d in view.deadlines] == [DeadlineState.MET]
    [refusal] = view.findings
    assert refusal.correction_event_id is None


def test_answer_to_a_correction_survives_an_unrelated_request() -> None:
    events = [
        obs("E1", "STAMMDATEN_SUBMIT", 0, "OP1", message_id="M1"),
        obs("R1", "STAMMDATEN_CONFIRM", 2, None, message_id="A1", business_outcome=Out.REJECTED),
        obs("E2", "STAMMDATEN_SUBMIT", 10, "OP1", message_id="M2"),
        obs("R2", "STAMMDATEN_CONFIRM", 12, None, message_id="A2", business_outcome=Out.ACCEPTED),
        obs("E3", "STAMMDATEN_SUBMIT", 30, "OP2", message_id="M3"),
        obs("R3", "STAMMDATEN_CONFIRM", 32, "OP2", message_id="A3", business_outcome=Out.ACCEPTED),
    ]
    for known in (4, 5, 6):
        view = run(events[:known], now=33, kind=ProcessType.MASTER_DATA)
        assert [d.reply_event_id for d in view.deadlines][:2] == ["R1", "R2"]
        [refusal] = view.findings
        assert refusal.recovered_at
    assert view.business_status is BusinessStatus.COMPLETED


def test_later_events_never_take_an_answer_away() -> None:
    """Random histories, read event by event. The partner does not name the operation of the request."""
    for seed in range(1500):
        rng, minute, events = random.Random(seed), 0, []
        for i in range(rng.randint(3, 7)):
            minute += rng.randint(1, 5)
            if i == 0 or rng.random() < 0.5:
                message = rng.choice([None, "M1", "M2", f"M-{i}"])
                own = rng.choice(["OP1", "OP2"])
                events.append(obs(f"E{i}", "STAMMDATEN_SUBMIT", minute, own, message_id=message))
            else:
                outcome = rng.choice([Out.ACCEPTED, Out.REJECTED])
                operation = rng.choice([None, "NB"])
                events.append(obs(f"R{i}", "STAMMDATEN_CONFIRM", minute, operation, business_outcome=outcome))
        before: dict[str, str | None] = {}
        for known in range(1, len(events) + 1):
            view = run(events[:known], now=minute + 1, kind=ProcessType.MASTER_DATA)
            after = {d.start_event_id: d.reply_event_id for d in view.deadlines}
            assert {k: v for k, v in before.items() if v}.items() <= after.items(), (seed, known)
            before = after
