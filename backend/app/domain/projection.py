"""Pure projection of one process from its full observation history.

``project`` has no I/O and does not depend on arrival order: observations are sorted by business time, so a
late or repeated event cannot overwrite a newer state. The worker re-runs it whenever something changes.
"""

from bisect import insort
from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from uuid import UUID

from app.domain.catalog import UNKNOWN_CAUSE, rules_by_code
from app.domain.enums import BusinessOutcome as Out
from app.domain.enums import BusinessStatus, DeadlineState, ProcessType
from app.domain.enums import TechnicalStatus as Tech
from app.domain.steps import REQUEST_OF, STEPS, StepDef, StepKind

PolicyAt = Callable[[datetime], "Policy"]
FAILED_STATES = (Tech.FAILED, Tech.ESCALATED)
NO_OPERATION = "-"
NOT_RECOVERED = datetime.max.replace(tzinfo=UTC)
SEVERITY = (
    BusinessStatus.BLOCKED,
    BusinessStatus.REJECTED,
    BusinessStatus.UNKNOWN,
    BusinessStatus.WAITING_FOR_REPLY,
    BusinessStatus.IN_PROGRESS,
    BusinessStatus.NEW,
    BusinessStatus.COMPLETED,
)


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
    def sort_key(self) -> tuple[datetime, int, int, int, str]:
        """At the same second a request comes before its reply; versions only order one message."""
        step = STEPS.get(self.step)
        rank = 0 if step and step.kind is StepKind.REQUEST else 1
        version = self.source_version if self.source_version is not None else -1
        return (self.occurred_at, rank, version, self.attempt_no or 0, self.event_id)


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
    proven: Mapping[str, datetime] | None = None,
) -> ProcessView:
    """``proven`` holds violations found earlier, by the request that waited. They need no new evidence."""
    ordered = sorted(events, key=lambda e: e.sort_key)
    if not ordered:
        raise ValueError("a process needs at least one observation")
    disputed = _disputed_outcomes(ordered)
    if disputed:
        # Nobody can tell which decision is valid, so neither of them counts as one.
        ordered = [replace(e, business_outcome=Out.UNKNOWN) if e.event_id in disputed else e for e in ordered]
    exchanges = _exchanges(ordered)
    folds = [
        _fold_exchange(
            op_id,
            evs,
            ordered,
            now=now,
            observed_until=observed_until,
            policy_at=policy_at,
            proven=proven or {},
        )
        for (op_id, _), evs in exchanges.items()
    ]
    last = ordered[-1]
    status, completed_at = _process_status(process_type, folds, ordered)
    current = max(folds, key=lambda f: (f.view.last_event_at, f.view.started_at))
    failure = None if completed_at else _unresolved_failure(exchanges.values())
    malo_flags = [e.malo_id_present for e in ordered if e.step == "MALO_IDENT_RESPONSE"]
    return ProcessView(
        business_status=status,
        technical_status=last.technical_status,
        current_step=current.view.step,
        started_at=ordered[0].occurred_at,
        last_event_at=last.occurred_at,
        completed_at=completed_at,
        waiting_since=min((f.waiting_since for f in folds if f.waiting_since), default=None),
        source_retry_count=max(f.view.attempts for f in folds) - 1,
        last_http_status=failure.http_status if failure else last.http_status,
        last_error_code=failure.error_code if failure else None,
        malo_id_known=malo_flags[-1] if malo_flags else None,
        needs_review=bool(disputed) or has_status_tie(ordered),
        operations=_merge_operations([f.view for f in folds]),
        deadlines=[deadline for fold in folds for deadline in fold.deadlines],
        findings=_merge_findings([finding for fold in folds for finding in fold.findings]),
    )


ExchangeKey = tuple[str, str | None]


def _exchanges(ordered: Sequence[Obs]) -> dict[ExchangeKey, list[Obs]]:
    """Group observations into exchanges: one request step with its reply inside one operation.

    A source may omit the operation id or use one id for the whole process, so the operation alone does not
    tell which request a reply belongs to.
    """
    grouped: dict[ExchangeKey, list[Obs]] = {}
    latest: dict[str, str | None] = {}
    first_known: dict[str, str] = {}
    for event in ordered:
        if event.step in REQUEST_OF:
            first_known.setdefault(event.operation_id or NO_OPERATION, REQUEST_OF[event.step])
    for event in ordered:
        op_id = event.operation_id or NO_OPERATION
        # An unknown step says nothing about its request; it stays with the exchange around it.
        request = REQUEST_OF.get(event.step) or latest.get(op_id) or first_known.get(op_id)
        latest[op_id] = request
        grouped.setdefault((op_id, request), []).append(event)
    return _adopt_replies(grouped)


def _adopt_replies(grouped: dict[ExchangeKey, list[Obs]]) -> dict[ExchangeKey, list[Obs]]:
    """Find the request for a linked reply that has none in its own operation.

    The partner may use its own operation id or none. Such a reply answers the only request that was open at
    its time. Nothing that happened later can take it away again. If several requests were open, the reply
    stays on its own.
    """
    asking = [key for key, events in grouped.items() if any(e.step == key[1] for e in events)]
    result = {key: list(grouped[key]) for key in grouped if key[1] is None or key in asking}
    exchanges = {key: _Exchange(key, grouped[key]) for key in asking}
    for origin, events in sorted(_orphans(grouped, result), key=lambda item: item[1][0].sort_key):
        askers = [exchanges[key] for key in asking if key[1] == origin[1]]
        for exchange in askers:
            exchange.advance(events[0].occurred_at)
        asked = [exchange for exchange in askers if exchange.delivered]
        waiting = [exchange for exchange in asked if exchange.is_open]
        # Without an open request it repeats an answer, or its request was logged after it.
        possible = waiting or asked or askers
        if len(possible) == 1:
            possible[0].add(events)
            result[possible[0].key].extend(events)
        else:
            result.setdefault(origin, []).extend(events)
    return {key: sorted(events, key=lambda e: e.sort_key) for key, events in result.items()}


def _orphans(
    grouped: dict[ExchangeKey, list[Obs]], placed: Container[ExchangeKey]
) -> list[tuple[ExchangeKey, list[Obs]]]:
    """Replies without a request. What belongs to one operation or message of the partner stays together."""
    units: dict[tuple[ExchangeKey, str], list[Obs]] = {}
    for key, events in grouped.items():
        if key in placed:
            continue
        for event in events:
            unit = "" if key[0] != NO_OPERATION else event.message_id or event.event_id
            units.setdefault((key, unit), []).append(event)
    return [(key, events) for (key, _), events in units.items()]


def _answers(event: Obs) -> bool:
    step = STEPS.get(event.step)
    return (
        step is not None
        and step.kind is StepKind.REPLY
        and (classify_failure(event, step) is not None or _has_content(event, step))
    )


class _Exchange:
    """Follows one exchange through time and knows whether the partner still owes an answer.

    After a refusal a new message asks again. A further status of the refused message does not.
    """

    def __init__(self, key: ExchangeKey, events: Iterable[Obs]) -> None:
        self.key = key
        self.is_open = False
        self.delivered = False  # a request that failed never reached the partner, so nobody can answer it
        self._events = sorted(events, key=lambda e: e.sort_key)
        self._position = 0
        self._may_ask = True  # a request opens the exchange: at the start and after a failure or refusal
        self._early = False  # a refusal was logged before its request
        self._asked: set[str | None] = set()
        self._answered: set[str | None] = set()

    def add(self, events: Iterable[Obs]) -> None:
        for event in events:
            insort(self._events, event, lo=self._position, key=lambda e: e.sort_key)

    def advance(self, moment: datetime) -> None:
        while self._position < len(self._events) and self._events[self._position].occurred_at <= moment:
            self._see(self._events[self._position])
            self._position += 1

    def _see(self, event: Obs) -> None:
        failed = classify_failure(event, STEPS.get(event.step)) is not None
        if _answers(event):
            self._early = failed and not self._asked
            self.is_open, self._may_ask = False, failed and bool(self._asked)
            self._answered = set(self._asked)
        elif event.step == self.key[1]:
            if failed:
                self.is_open, self._may_ask, self._early = False, True, False
            elif self._early:
                self._may_ask, self._early = True, False
                self._answered.add(event.message_id)
            elif self._may_ask and (event.message_id is None or event.message_id not in self._answered):
                self.is_open, self._may_ask = True, False
            self.delivered = self.delivered or not failed
            self._asked.add(event.message_id)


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
    if _disputed_outcomes(ordered):
        return True
    return any(
        first.technical_status != other.technical_status
        for twins in _unordered_twins(ordered)
        for first, other in pairwise(twins)
    )


def _disputed_outcomes(ordered: Sequence[Obs]) -> set[str]:
    """Events whose business outcomes contradict each other. A missing outcome contradicts nothing."""
    disputed: set[str] = set()
    for twins in _unordered_twins(ordered):
        decided = [e for e in twins if e.business_outcome not in (None, Out.UNKNOWN)]
        if len({e.business_outcome for e in decided}) > 1:
            disputed |= {e.event_id for e in decided}
    return disputed


def _unordered_twins(ordered: Sequence[Obs]) -> list[list[Obs]]:
    """Observations of the same message, step and time that no source version puts in order."""
    groups: dict[tuple[str, str, datetime], list[Obs]] = {}
    for event in ordered:
        if event.message_id is not None and event.source_version is None:
            groups.setdefault((event.message_id, event.step, event.occurred_at), []).append(event)
    return [twins for twins in groups.values() if len(twins) > 1]


@dataclass
class _Wait:
    start: Obs
    reply: Obs | None = None  # with business content
    receipt: Obs | None = None  # the reply message arrived, but its content was not reported
    ended_by: Obs | None = None  # a newer request replaced this wait


@dataclass
class _Fold:
    view: OperationView
    findings: list[Finding]
    deadlines: list[DeadlineView]
    waiting_since: datetime | None
    succeeded_step: StepDef | None


@dataclass
class _Progress:
    """What the events of one exchange have shown so far."""

    failures: dict[str, list[Obs]] = field(default_factory=dict)
    waits: list[_Wait] = field(default_factory=list)
    answers: list[Obs] = field(default_factory=list)
    successes: list[Obs] = field(default_factory=list)
    success: Obs | None = None
    correction: Obs | None = None
    last_failure: Obs | None = None
    receipt: Obs | None = None  # latest reply without content, as long as no answer replaced it
    early: Obs | None = None  # an answer that was logged before the delivery of its request
    asked: bool = False
    asked_by: set[str] = field(default_factory=set)
    answered: set[str] = field(default_factory=set)  # messages that had asked when the first answer came

    @property
    def wait(self) -> _Wait | None:
        return self.waits[-1] if self.waits and self.waits[-1].ended_by is None else None

    def add(self, event: Obs) -> None:
        step = STEPS.get(event.step)
        code = classify_failure(event, step)
        if code is not None:
            self.failures.setdefault(code, []).append(event)
            self.last_failure, self.success, self.correction = event, None, None
        if step is None:
            return
        if step.kind is StepKind.REPLY:
            self._add_reply(event, step, code)
        else:
            if code is not None:
                self._end_wait(event)
                self.early = None
            elif event.technical_status is Tech.COMPLETED:
                self._add_delivered_request(event)
            self.asked = True
            if event.message_id:
                self.asked_by.add(event.message_id)

    def _add_reply(self, event: Obs, step: StepDef, code: str | None) -> None:
        if code is not None or _has_content(event, step):
            self.answers.append(event)
            self.receipt = None
            if self.wait is None:
                if self.early is None:
                    self.answered = set(self.asked_by)
                self.early = event
            elif self.wait.reply is None:
                self.answered = set(self.asked_by)
                self.wait.reply = event
        elif event.technical_status is Tech.COMPLETED:
            self.receipt = event
            if self.wait and self.wait.receipt is None:
                self.wait.receipt = event
        if code is None and event.business_outcome in step.positive:
            self.success = event
            self.successes.append(event)

    def _add_delivered_request(self, event: Obs) -> None:
        repeated = event.message_id is not None and event.message_id in self.answered
        wait = self.wait
        if wait:
            # A repeated status of an answered request must not restart the wait; a corrected one must.
            corrected = wait.reply is not None and self.last_failure is not None and self.success is None
            if not corrected or repeated:
                return
            self._end_wait(event)
        # A log may note the delivery after the reply. That reply still answers this request, unless it was
        # a refusal and the partner now receives a different message: then the request is a correction.
        early = self.early
        if early is None or (early is self.last_failure and self.asked and not repeated):
            early = None
            if self.last_failure:
                self.correction, self.receipt = event, None
        elif event.message_id:
            self.answered.add(event.message_id)
        self.waits.append(_Wait(event, reply=early, receipt=self.receipt))
        self.early = None

    def _end_wait(self, event: Obs) -> None:
        if self.wait:
            self.wait.ended_by = event


def _has_content(event: Obs, step: StepDef) -> bool:
    """Whether a reply says something about the business result. "In progress" or "unknown" does not."""
    if not step.positive:
        return event.technical_status is Tech.COMPLETED
    return event.business_outcome not in (None, Out.UNKNOWN)


def _fold_exchange(
    op_id: str,
    events: list[Obs],
    all_events: list[Obs],
    *,
    now: datetime,
    observed_until: datetime,
    policy_at: PolicyAt,
    proven: Mapping[str, datetime],
) -> _Fold:
    seen = _Progress()
    for event in events:
        seen.add(event)

    findings = []
    for code, items in seen.failures.items():
        # Each cause has its own recovery: a later, different failure does not take it away.
        recovery = next((e for e in seen.successes if e.sort_key > items[-1].sort_key), None)
        findings.append(
            Finding(
                code=code,
                operation_id=op_id,
                step=items[-1].step,
                occurrences=tuple(Occurrence(e.event_id, e.occurred_at) for e in items),
                evidence_ids=_evidence(code, items, seen.wait.start if seen.wait else None, all_events),
                source_retry_count=max(e.attempt_no or 1 for e in items) - 1,
                recovered_at=recovery.occurred_at if recovery else None,
                recovery_event_id=recovery.event_id if recovery else None,
                correction_event_id=seen.correction.event_id if seen.correction else None,
            )
        )

    deadlines = []
    for wait in seen.waits:
        policy = policy_at(wait.start.occurred_at)
        seen_until = max(observed_until, proven.get(wait.start.event_id, observed_until))
        deadline = evaluate_deadline(op_id, wait, now=now, observed_until=seen_until, policy=policy)
        deadlines.append(deadline)
        code_missing = STEPS[wait.start.step].missing_reply_code
        if deadline.breached_at and code_missing:
            findings.append(
                _overdue_finding(code_missing, wait, deadline, seen.answers, min(now, seen_until), policy)
            )

    first, last = events[0], events[-1]
    current = deadlines[-1] if seen.wait else None
    waiting = seen.wait is not None and seen.wait.reply is None and seen.receipt is None
    return _Fold(
        view=OperationView(
            operation_id=op_id,
            step=last.step,
            state=_operation_state(seen, waiting, current, last),
            started_at=first.occurred_at,
            last_event_at=last.occurred_at,
            attempts=max((e.attempt_no or 1 for e in events), default=1),
            ended_at=seen.success.occurred_at if seen.success else None,
        ),
        findings=findings,
        deadlines=deadlines,
        waiting_since=seen.wait.start.occurred_at if waiting and seen.wait else None,
        succeeded_step=STEPS.get(seen.success.step) if seen.success else None,
    )


def _operation_state(
    seen: _Progress, waiting: bool, deadline: DeadlineView | None, last: Obs
) -> BusinessStatus:
    if seen.success:
        return BusinessStatus.COMPLETED
    if seen.last_failure and not seen.correction:
        if seen.last_failure.business_outcome is Out.REJECTED:
            return BusinessStatus.REJECTED
        return BusinessStatus.BLOCKED
    if waiting:
        if deadline and deadline.state is DeadlineState.OBSERVATION_GAP:
            return BusinessStatus.UNKNOWN
        return BusinessStatus.WAITING_FOR_REPLY
    if seen.receipt:
        return BusinessStatus.UNKNOWN
    if last.technical_status in (Tech.CANCELLED, Tech.DISCARDED, Tech.ABANDONED, Tech.UNKNOWN):
        return BusinessStatus.UNKNOWN
    step = STEPS.get(last.step)
    if step and step.opens_process:
        return BusinessStatus.NEW
    return BusinessStatus.IN_PROGRESS


def _merge_operations(views: list[OperationView]) -> list[OperationView]:
    """One entry per operation id. If its exchanges disagree, the most serious state wins."""
    merged: dict[str, OperationView] = {}
    for view in views:
        other = merged.get(view.operation_id)
        if other is None:
            merged[view.operation_id] = view
            continue
        latest = max(other, view, key=lambda v: (v.last_event_at, v.started_at))
        open_end = other.ended_at is None or view.ended_at is None
        merged[view.operation_id] = OperationView(
            operation_id=view.operation_id,
            step=latest.step,
            state=min(other.state, view.state, key=SEVERITY.index),
            started_at=min(other.started_at, view.started_at),
            last_event_at=latest.last_event_at,
            attempts=max(other.attempts, view.attempts),
            ended_at=None if open_end else max(filter(None, (other.ended_at, view.ended_at))),
        )
    return list(merged.values())


def _merge_findings(findings: list[Finding]) -> list[Finding]:
    """One finding per operation and cause, recovered only when every part of it is."""
    merged: dict[tuple[str, str], Finding] = {}
    for finding in findings:
        key = (finding.operation_id, finding.code)
        other = merged.get(key)
        if other is None:
            merged[key] = finding
            continue
        latest = max(other, finding, key=lambda f: f.recovered_at or NOT_RECOVERED)
        merged[key] = replace(
            finding,
            occurrences=tuple(
                sorted({*other.occurrences, *finding.occurrences}, key=lambda o: (o.at, o.key))
            ),
            evidence_ids=tuple(dict.fromkeys((*other.evidence_ids, *finding.evidence_ids))),
            source_retry_count=max(other.source_retry_count, finding.source_retry_count),
            recovered_at=latest.recovered_at,
            recovery_event_id=latest.recovery_event_id,
            correction_event_id=finding.correction_event_id or other.correction_event_id,
            escalated=other.escalated or finding.escalated,
        )
    return list(merged.values())


def evaluate_deadline(
    op_id: str, wait: _Wait, *, now: datetime, observed_until: datetime, policy: Policy
) -> DeadlineView:
    """Calendar duration in UTC. A reply exactly on the deadline is on time.

    A breach needs evidence: the source must have been read and processed completely up to the
    deadline, no matter whether a late reply is known or none. Otherwise the
    state is OBSERVATION_GAP, because lost visibility proves nothing about the partner.
    """
    start = wait.start
    reply = wait.reply or wait.receipt
    if reply is None and wait.ended_by:
        now = min(now, wait.ended_by.occurred_at)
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
    if reply is None and wait.ended_by and state is not DeadlineState.OBSERVATION_GAP:
        state = DeadlineState.CANCELLED  # nobody waits any more, but a proven breach stays in the history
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
        resolved_at=max(reply.occurred_at, start.occurred_at) if reply else None,
    )


def _overdue_finding(
    code: str, wait: _Wait, deadline: DeadlineView, answers: list[Obs], seen_until: datetime, policy: Policy
) -> Finding:
    assert deadline.breached_at
    # A replaced wait never gets a reply of its own; the next answer of the partner ends the silence.
    ended = wait.ended_by
    reply = wait.reply or next((a for a in answers if ended and a.sort_key > ended.sort_key), None)
    last_seen = wait.reply or wait.receipt or ended
    open_until = min(seen_until, last_seen.occurred_at) if last_seen else seen_until
    evidence = [deadline.start_event_id, *([reply.event_id] if reply else [])]
    return Finding(
        code=code,
        operation_id=deadline.operation_id,
        step=deadline.step,
        occurrences=(Occurrence(f"deadline:{deadline.start_event_id}", deadline.breached_at),),
        evidence_ids=tuple(evidence),
        recovered_at=reply.occurred_at if reply else None,
        recovery_event_id=reply.event_id if reply else None,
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
