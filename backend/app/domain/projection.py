"""Pure projection of one process from its full observation history.

``project`` has no I/O and does not depend on arrival order: observations are sorted by business time, so a
late or repeated event cannot overwrite a newer state. The worker re-runs it whenever something changes.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from app.domain.catalog import UNKNOWN_CAUSE, rules_by_code
from app.domain.enums import BusinessOutcome as Out
from app.domain.enums import BusinessStatus, DeadlineState, ProcessType
from app.domain.enums import TechnicalStatus as Tech
from app.domain.steps import STEPS, StepDef, StepKind

PolicyAt = Callable[[datetime], "Policy"]
FAILED_STATES = (Tech.FAILED, Tech.ESCALATED)
NO_OPERATION = "-"


@dataclass(frozen=True)
class Policy:
    version_id: UUID | None = None
    warn_after: timedelta = timedelta(minutes=10)
    breach_after: timedelta = timedelta(minutes=15)
    escalate_after: timedelta = timedelta(minutes=60)


@dataclass(frozen=True)
class Obs:
    event_id: str
    step: str
    occurred_at: datetime
    technical_status: Tech
    operation_id: str | None = None
    message_id: str | None = None
    source_version: int | None = None
    business_outcome: Out | None = None
    http_status: int | None = None
    error_code: str | None = None
    malo_id_present: bool | None = None
    melo_id_present: bool | None = None
    attempt_no: int | None = None

    @property
    def sort_key(self) -> tuple[datetime, int, int, str]:
        version = self.source_version if self.source_version is not None else -1
        return (self.occurred_at, version, self.attempt_no or 0, self.event_id)


@dataclass(frozen=True)
class DeadlineView:
    operation_id: str
    step: str
    start_event_id: str
    started_at: datetime
    warn_at: datetime
    breach_at: datetime
    state: DeadlineState
    policy_version_id: UUID | None = None
    breached_at: datetime | None = None
    reply_event_id: str | None = None
    resolved_at: datetime | None = None


@dataclass(frozen=True)
class Occurrence:
    key: str
    at: datetime


@dataclass(frozen=True)
class Finding:
    code: str
    operation_id: str
    step: str
    occurrences: tuple[Occurrence, ...]
    evidence_ids: tuple[str, ...]
    source_retry_count: int = 0
    recovered_at: datetime | None = None
    recovery_event_id: str | None = None
    correction_event_id: str | None = None
    escalated: bool = False


@dataclass
class OperationView:
    operation_id: str
    step: str
    state: BusinessStatus
    started_at: datetime
    last_event_at: datetime
    attempts: int
    ended_at: datetime | None = None


@dataclass
class ProcessView:
    business_status: BusinessStatus
    technical_status: Tech
    current_step: str
    started_at: datetime
    last_event_at: datetime
    completed_at: datetime | None
    waiting_since: datetime | None
    source_retry_count: int
    last_http_status: int | None
    last_error_code: str | None
    malo_id_known: bool | None
    needs_review: bool
    operations: list[OperationView] = field(default_factory=list)
    deadlines: list[DeadlineView] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)


def classify_failure(event: Obs, step: StepDef | None) -> str | None:
    """Return the problem code of a failed or rejected observation, or None when it is no failure."""
    outcome = event.business_outcome
    if step and step.requires_malo and event.malo_id_present is False:
        return "MISSING_MALO_ID"
    if step and step.requires_melo and event.melo_id_present is False:
        return "MISSING_MELO_ID"
    rejected = outcome in (Out.VALIDATION_REJECTED, Out.PROCESSING_ERROR, Out.REJECTED)
    if event.technical_status in FAILED_STATES or rejected:
        return _failure_code(event, step)
    if outcome == Out.AMBIGUOUS:
        return "MALO_AMBIGUOUS"
    if outcome == Out.NOT_FOUND:
        return "MALO_NOT_FOUND"
    if step and Out.IDENTIFIED in step.positive and outcome == Out.IDENTIFIED:
        return "MALO_AMBIGUOUS" if event.malo_id_present is False else None
    return None


def _failure_code(event: Obs, step: StepDef | None) -> str:
    code = event.error_code
    if code == "MISSING_MALO_ID" and not (step and step.requires_malo):
        # The identifier is not mandatory here, so the reported code does not explain the failure.
        return UNKNOWN_CAUSE
    if code is not None:
        rule = rules_by_code().get(code)
        return rule.code if rule and rule.trigger == "event" else UNKNOWN_CAUSE
    if event.business_outcome == Out.REJECTED and step and step.rejected_code:
        return step.rejected_code
    if event.business_outcome == Out.PROCESSING_ERROR and step and step.rejected_code:
        return step.rejected_code
    if event.http_status in (502, 503):
        return "PARTNER_ENDPOINT_UNAVAILABLE"
    if event.http_status in (408, 504):
        return "PARTNER_TIMEOUT"
    return UNKNOWN_CAUSE


def project(
    process_type: ProcessType,
    events: Iterable[Obs],
    *,
    now: datetime,
    observed_until: datetime,
    policy_at: PolicyAt,
) -> ProcessView:
    ordered = sorted(events, key=lambda e: e.sort_key)
    if not ordered:
        raise ValueError("a process needs at least one observation")
    operations: dict[str, list[Obs]] = {}
    for event in ordered:
        operations.setdefault(event.operation_id or NO_OPERATION, []).append(event)
    _adopt_replies_without_operation(operations)

    folds = [
        _fold_operation(op_id, evs, ordered, now=now, observed_until=observed_until, policy_at=policy_at)
        for op_id, evs in operations.items()
    ]
    last = ordered[-1]
    findings = [finding for fold in folds for finding in fold.findings]
    status, completed_at = _process_status(process_type, folds, ordered)
    current = max(folds, key=lambda f: (f.view.last_event_at, f.view.started_at))
    failure = None if completed_at else _unresolved_failure(operations.values())
    malo_flags = [e.malo_id_present for e in ordered if e.step == "MALO_IDENT_RESPONSE"]
    return ProcessView(
        business_status=status,
        technical_status=last.technical_status,
        current_step=current.current_step,
        started_at=ordered[0].occurred_at,
        last_event_at=last.occurred_at,
        completed_at=completed_at,
        waiting_since=min((f.waiting_since for f in folds if f.waiting_since), default=None),
        source_retry_count=max(f.retry_count for f in folds),
        last_http_status=failure.http_status if failure else last.http_status,
        last_error_code=failure.error_code if failure else None,
        malo_id_known=malo_flags[-1] if malo_flags else None,
        needs_review=has_status_tie(ordered),
        operations=[f.view for f in folds],
        deadlines=[f.deadline for f in folds if f.deadline],
        findings=findings,
    )


def _adopt_replies_without_operation(operations: dict[str, list[Obs]]) -> None:
    """A linked reply without an operation id belongs to the only operation that asks for this reply step."""
    for event in list(operations.get(NO_OPERATION, [])):
        askers = [
            op_id
            for op_id, items in operations.items()
            if op_id != NO_OPERATION
            and any((step := STEPS.get(e.step)) and step.reply_step == event.step for e in items)
        ]
        if len(askers) == 1:
            operations[NO_OPERATION].remove(event)
            operations[askers[0]].append(event)
            operations[askers[0]].sort(key=lambda e: e.sort_key)
    if not operations.get(NO_OPERATION, True):
        del operations[NO_OPERATION]


def _is_error(event: Obs) -> bool:
    return bool(event.error_code) or (event.http_status or 0) >= 400


def _unresolved_failure(operations: Iterable[list[Obs]]) -> Obs | None:
    """The latest error that no later delivery of the same operation has replaced."""
    errors: list[Obs] = []
    for events in operations:
        position = next((i for i in reversed(range(len(events))) if _is_error(events[i])), None)
        if position is None:
            continue
        later = events[position + 1 :]
        if not any(e.technical_status is Tech.COMPLETED for e in later):
            errors.append(events[position])
    return max(errors, key=lambda e: e.sort_key, default=None)


def has_status_tie(ordered: Sequence[Obs]) -> bool:
    """Same message, same time, no source version, contradictory final states: a person has to decide."""
    seen: dict[tuple[str, datetime], Obs] = {}
    for event in ordered:
        if event.message_id is None or event.source_version is not None:
            continue
        previous = seen.setdefault((event.message_id, event.occurred_at), event)
        if previous.technical_status != event.technical_status and previous.step == event.step:
            return True
    return False


@dataclass
class _Fold:
    view: OperationView
    current_step: str
    findings: list[Finding]
    deadline: DeadlineView | None
    waiting_since: datetime | None
    retry_count: int
    succeeded_step: StepDef | None


def _fold_operation(
    op_id: str,
    events: list[Obs],
    all_events: list[Obs],
    *,
    now: datetime,
    observed_until: datetime,
    policy_at: PolicyAt,
) -> _Fold:
    failures: dict[str, list[Obs]] = {}
    wait_start: Obs | None = None
    reply: Obs | None = None
    success: Obs | None = None
    correction: Obs | None = None
    last_failure: Obs | None = None
    request_step: StepDef | None = None

    for event in events:
        step = STEPS.get(event.step)
        if step and step.kind is StepKind.REQUEST:
            request_step = step
        code = classify_failure(event, step)
        if step and step.kind is StepKind.REPLY and wait_start and reply is None:
            reply = event
        if code is not None:
            failures.setdefault(code, []).append(event)
            last_failure, success, correction = event, None, None
            if step and step.kind is StepKind.REQUEST:
                wait_start, reply = None, None
            continue
        if step is None:
            continue
        if step.kind is StepKind.REQUEST:
            # A repeated status of an answered request must not restart the wait; a corrected one must.
            corrected = reply is not None and last_failure is not None and success is None
            if event.technical_status is Tech.COMPLETED and (wait_start is None or corrected):
                wait_start, reply = event, None
                correction = event if last_failure else None
        elif event.business_outcome in step.positive:
            success = event

    first, last = events[0], events[-1]
    attempts = max((e.attempt_no or 1 for e in events), default=1)
    retry_count = attempts - 1
    findings = [
        Finding(
            code=code,
            operation_id=op_id,
            step=items[-1].step,
            occurrences=tuple(Occurrence(e.event_id, e.occurred_at) for e in items),
            evidence_ids=_evidence(code, items, wait_start, all_events),
            source_retry_count=max(e.attempt_no or 1 for e in items) - 1,
            recovered_at=success.occurred_at if success else None,
            recovery_event_id=success.event_id if success else None,
            correction_event_id=correction.event_id if correction else None,
        )
        for code, items in failures.items()
    ]

    deadline = None
    if wait_start and request_step and request_step.reply_step:
        policy = policy_at(wait_start.occurred_at)
        deadline = evaluate_deadline(
            op_id, wait_start, reply, now=now, observed_until=observed_until, policy=policy
        )
        if deadline.breached_at and request_step.missing_reply_code:
            findings.append(_overdue_finding(request_step, deadline, now, observed_until, policy))

    waiting = wait_start is not None and reply is None
    state = _operation_state(failures, last_failure, success, correction, waiting, deadline, last)
    return _Fold(
        view=OperationView(
            operation_id=op_id,
            step=last.step,
            state=state,
            started_at=first.occurred_at,
            last_event_at=last.occurred_at,
            attempts=attempts,
            ended_at=success.occurred_at if success else None,
        ),
        current_step=last.step,
        findings=findings,
        deadline=deadline,
        waiting_since=wait_start.occurred_at if waiting and wait_start else None,
        retry_count=retry_count,
        succeeded_step=STEPS.get(success.step) if success else None,
    )


def _operation_state(
    failures: dict[str, list[Obs]],
    last_failure: Obs | None,
    success: Obs | None,
    correction: Obs | None,
    waiting: bool,
    deadline: DeadlineView | None,
    last: Obs,
) -> BusinessStatus:
    if success:
        return BusinessStatus.COMPLETED
    if last_failure and not correction:
        if last_failure.business_outcome is Out.REJECTED:
            return BusinessStatus.REJECTED
        return BusinessStatus.BLOCKED
    if waiting:
        if deadline and deadline.state is DeadlineState.OBSERVATION_GAP:
            return BusinessStatus.UNKNOWN
        return BusinessStatus.WAITING_FOR_REPLY
    if last.technical_status in (Tech.CANCELLED, Tech.DISCARDED, Tech.ABANDONED, Tech.UNKNOWN):
        return BusinessStatus.UNKNOWN
    step = STEPS.get(last.step)
    if step and step.opens_process:
        return BusinessStatus.NEW
    return BusinessStatus.IN_PROGRESS


def evaluate_deadline(
    op_id: str,
    start: Obs,
    reply: Obs | None,
    *,
    now: datetime,
    observed_until: datetime,
    policy: Policy,
) -> DeadlineView:
    """Calendar duration in UTC. A reply exactly on the deadline is on time.

    A breach needs evidence: the source must have been read and processed completely up to the
    deadline, no matter whether a late reply is known or none. Otherwise the
    state is OBSERVATION_GAP, because lost visibility proves nothing about the partner.
    """
    warn_at = start.occurred_at + policy.warn_after
    breach_at = start.occurred_at + policy.breach_after
    seen_until = min(now, observed_until)
    breached_at = None
    if reply is not None and reply.occurred_at <= breach_at:
        state = DeadlineState.MET
    elif reply is not None and seen_until >= breach_at:
        state, breached_at = DeadlineState.MET_LATE, breach_at
    elif reply is not None:
        # An earlier reply may still wait in the backlog, so "too late" is not proven yet.
        state = DeadlineState.OBSERVATION_GAP
    elif seen_until >= breach_at:
        state, breached_at = DeadlineState.BREACHED, breach_at
    elif now >= breach_at:
        state = DeadlineState.OBSERVATION_GAP
    elif seen_until >= warn_at:
        state = DeadlineState.WARNING
    else:
        state = DeadlineState.RUNNING
    return DeadlineView(
        operation_id=op_id,
        step=start.step,
        start_event_id=start.event_id,
        started_at=start.occurred_at,
        warn_at=warn_at,
        breach_at=breach_at,
        state=state,
        policy_version_id=policy.version_id,
        breached_at=breached_at,
        reply_event_id=reply.event_id if reply else None,
        resolved_at=reply.occurred_at if reply else None,
    )


def _overdue_finding(
    step: StepDef, deadline: DeadlineView, now: datetime, observed_until: datetime, policy: Policy
) -> Finding:
    assert step.missing_reply_code
    assert deadline.breached_at
    evidence = [deadline.start_event_id]
    if deadline.reply_event_id:
        evidence.append(deadline.reply_event_id)
    open_until = deadline.resolved_at or min(now, observed_until)
    return Finding(
        code=step.missing_reply_code,
        operation_id=deadline.operation_id,
        step=deadline.step,
        occurrences=(Occurrence(f"deadline:{deadline.start_event_id}", deadline.breached_at),),
        evidence_ids=tuple(evidence),
        recovered_at=deadline.resolved_at,
        recovery_event_id=deadline.reply_event_id,
        escalated=open_until >= deadline.started_at + policy.escalate_after,
    )


def _evidence(code: str, items: list[Obs], wait: Obs | None, all_events: list[Obs]) -> tuple[str, ...]:
    ids: list[str] = []
    if code == "MISSING_MALO_ID":
        ids += [
            e.event_id
            for e in all_events
            if e.step == "MALO_IDENT_RESPONSE" and e.malo_id_present and e.occurred_at <= items[0].occurred_at
        ][-1:]
    elif wait and wait.occurred_at <= items[0].occurred_at:
        ids.append(wait.event_id)
    ids += [items[0].event_id, items[-1].event_id]
    return tuple(dict.fromkeys(ids))


def _process_status(
    process_type: ProcessType, folds: list[_Fold], ordered: list[Obs]
) -> tuple[BusinessStatus, datetime | None]:
    states = [fold.view.state for fold in folds]
    for blocking in (BusinessStatus.BLOCKED, BusinessStatus.REJECTED):
        if blocking in states:
            return blocking, None
    for pending in (BusinessStatus.UNKNOWN, BusinessStatus.WAITING_FOR_REPLY):
        if pending in states:
            return pending, None
    done = [f for f in folds if f.succeeded_step and process_type in f.succeeded_step.completes]
    if done and all(state is BusinessStatus.COMPLETED for state in states):
        return BusinessStatus.COMPLETED, max(f.view.last_event_at for f in done)
    if len(ordered) == 1 and states == [BusinessStatus.NEW]:
        return BusinessStatus.NEW, None
    return BusinessStatus.IN_PROGRESS, None
