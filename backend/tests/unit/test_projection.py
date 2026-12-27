"""Pure rules: statuses, evidence, deadlines and order of arrival. No database, no clock."""

import random
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import BusinessOutcome as Out
from app.domain.enums import BusinessStatus, DeadlineState, ProcessType
from app.domain.enums import TechnicalStatus as Tech
from app.domain.projection import Obs, Policy, ProcessView, project

T0 = datetime(2026, 1, 15, 9, 0, tzinfo=UTC)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def obs(event_id: str, step: str, minute: float, op: str = "ID", **fields: object) -> Obs:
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
