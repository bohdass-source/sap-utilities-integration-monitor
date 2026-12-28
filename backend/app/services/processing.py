"""Turn inbox events into linked observations and rebuild the affected projections.

One advisory lock per workspace serializes correlation. That closes the race in which a reply and its
request are processed at the same time and neither sees the other.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, any_, case, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import workspace_now
from app.domain import linking
from app.domain.enums import (
    ACTIVE_INCIDENT_STATUSES,
    BusinessOutcome,
    DeadlineState,
    LinkState,
    ProcessType,
    TechnicalStatus,
)
from app.domain.events import redact_text
from app.domain.projection import Obs, Occurrence, Policy, PolicyAt, ProcessView, has_status_tie, project
from app.domain.steps import STEPS, StepKind
from app.persistence.models import (
    Deadline,
    InboxEvent,
    Incident,
    Interface,
    Link,
    Message,
    Observation,
    Partner,
    PolicyVersion,
    Process,
    ProcessStep,
    Quarantine,
    Source,
    Workspace,
)
from app.services import audit, incidents, jobs
from app.services.freshness import horizons

OPEN_DEADLINES = (DeadlineState.RUNNING, DeadlineState.WARNING, DeadlineState.OBSERVATION_GAP)


async def lock_workspace(session: AsyncSession, workspace_id: uuid.UUID) -> Workspace:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": f"ws:{workspace_id}"}
    )
    return (
        await session.scalars(
            select(Workspace).where(Workspace.id == workspace_id).execution_options(populate_existing=True)
        )
    ).one()


async def process_payloads(
    session: AsyncSession, workspace_id: uuid.UUID, payloads: Sequence[dict[str, Any]]
) -> None:
    """Idempotent: events that already have an observation only trigger a rebuild with the same result."""
    workspace = await lock_workspace(session, workspace_id)
    inbox_ids = [uuid.UUID(p["inbox_id"]) for p in payloads if "inbox_id" in p]
    conflict_ids = [uuid.UUID(p["conflict_inbox_id"]) for p in payloads if "conflict_inbox_id" in p]
    correlator = _Correlator(session, workspace)
    # A conflict job may overtake the job of the event it refers to, so that event is included here.
    await correlator.run(list(dict.fromkeys([*inbox_ids, *conflict_ids])))
    await rebuild_messages(session, workspace, correlator.message_keys)
    await rebuild(session, workspace, correlator.touched)
    for inbox_id in conflict_ids:
        await _handle_conflict(session, workspace, inbox_id)
    # The horizon may have moved, so due deadlines are judged again once the backlog is gone.
    await jobs.enqueue(session, workspace_id, jobs.EVALUATE, {}, dedupe_key="evaluate")


class _Correlator:
    """Finds the process of every message. The rules are in ``app.domain.linking``."""

    def __init__(self, session: AsyncSession, workspace: Workspace) -> None:
        self.session = session
        self.workspace = workspace
        self.now = workspace_now(workspace)
        self.touched: set[uuid.UUID] = set()
        self.message_keys: set[tuple[uuid.UUID, str]] = set()
        self.processes: dict[str, Process] = {}
        self.partners: dict[str, uuid.UUID] = {}

    async def run(self, inbox_ids: list[uuid.UUID]) -> None:
        if not inbox_ids:
            return
        s, ws = self.session, self.workspace
        existing = {
            o.inbox_id: o
            for o in await s.scalars(select(Observation).where(Observation.inbox_id.in_(inbox_ids)))
        }
        self.touched |= {o.process_id for o in existing.values() if o.process_id}
        rows = [r for r in await s.scalars(select(InboxEvent).where(InboxEvent.id.in_(inbox_ids)))]
        await _register_references(s, [row for row in rows if row.id not in existing])
        interfaces = await _key_map(s, Interface.interface_key, Interface.id, Interface.workspace_id == ws.id)
        fresh = [_observation(row, interfaces) for row in rows if row.id not in existing]
        fresh.sort(key=lambda o: (o.occurred_at, o.event_id))
        if not fresh:
            return
        self.partners = await _key_map(s, Partner.partner_key, Partner.id, Partner.workspace_id == ws.id)
        waiting = await self._follow_references(fresh)
        await s.flush()  # the processes first, because the observations refer to them
        s.add_all(fresh)
        await s.flush()
        await self._decide([*fresh, *waiting])

    async def follow(self, observation: Observation) -> None:
        """A person linked this observation; waiting messages with the same reference belong to it, too."""
        self._touch(observation)
        await self._decide([observation])

    async def _follow_references(self, fresh: Sequence[Observation]) -> list[Observation]:
        """Assign what names its process. Returns the earlier messages that waited for one of these."""
        refs = {o.process_ref for o in fresh if o.process_ref}
        for process in await self.session.scalars(
            select(Process).where(Process.workspace_id == self.workspace.id, Process.process_key.in_(refs))
        ):
            self.processes[process.process_key] = process
        for o in fresh:
            self._touch(o)
            step = STEPS.get(o.step)
            opens = step is not None and step.opens_process and o.process_type is not None
            if o.process_ref and o.process_ref not in self.processes and opens:
                self._create_process(o)
        waiting = list(
            await self.session.scalars(
                select(Observation)
                .where(
                    Observation.workspace_id == self.workspace.id,
                    Observation.link_state == LinkState.PENDING,
                    Observation.process_ref.in_(self.processes),
                )
                .order_by(Observation.occurred_at, Observation.event_id)
            )
        )
        for o in (*fresh, *waiting):
            if not o.process_ref:
                continue
            named = self.processes.get(o.process_ref)
            if named is None:
                o.link_reason = "Der Ursprungsvorgang ist noch nicht eingegangen."
                continue
            o.process_id, o.link_state, o.link_reason = named.id, LinkState.LINKED, None
            self._touch(o)
        return waiting

    def _touch(self, o: Observation) -> None:
        if o.process_id:
            self.touched.add(o.process_id)
        if o.message_id:
            self.message_keys.add((o.source_id, o.message_id))

    async def _decide(self, changed: Sequence[Observation]) -> None:
        """Decide again about every message that the changed ones may concern, also about linked ones."""
        concerned = await self._concerned(changed)
        if not concerned:
            return
        facts = await self._facts(concerned)
        decisions = linking.decide(facts, [_unassigned(o) for o, _ in concerned.values()])
        withdrawn: list[tuple[uuid.UUID, str]] = []
        for o, link in sorted(concerned.values(), key=lambda row: (row[0].occurred_at, row[0].event_id)):
            decision = decisions[o.id]
            if o.process_id and o.process_id == decision.process_id:
                assert link
                assert decision.method
                link.method = decision.method
                continue
            if o.process_id:
                self._touch(o)
                withdrawn.append((o.process_id, o.event_id))
                o.version += 1
            if link:
                await self.session.delete(link)
            o.process_id, o.link_state, o.link_reason = decision.process_id, decision.state, decision.reason
            if decision.process_id:
                self._touch(o)
                self.session.add(
                    Link(
                        workspace_id=o.workspace_id,
                        observation_id=o.id,
                        process_id=decision.process_id,
                        method=decision.method,
                        created_at=self.now,
                    )
                )
        await self.session.flush()
        ids = {process_id for process_id, _ in withdrawn}
        rows = await self.session.execute(select(Process.id, Process.process_key).where(Process.id.in_(ids)))
        names = {process_id: process_key for process_id, process_key in rows}
        for process_id, event_id in withdrawn:
            audit.record(
                self.session,
                self.workspace.id,
                audit.SYSTEM,
                "observation.link_withdrawn",
                "process",
                names[process_id],
                self.now,
                event_id=event_id,
            )

    async def _concerned(
        self, changed: Sequence[Observation]
    ) -> dict[uuid.UUID, tuple[Observation, Link | None]]:
        """Messages without a process reference that share an id with a change, directly or through others.

        A process counts as well: when it gets to know a partner, everything with its ids is judged anew.
        """
        s, ws = self.session, self.workspace.id
        found: dict[uuid.UUID, tuple[Observation, Link | None]] = {
            o.id: (o, None) for o in changed if o.link_state != LinkState.LINKED and not o.process_ref
        }
        operations, correlations, processes = _Reach[str](), _Reach[str](), _Reach[uuid.UUID]()
        operations.add(o.operation_id for o in changed)
        correlations.add(o.correlation_id for o in changed)
        processes.add(self.touched)
        while operations.unread or correlations.unread or processes.unread:
            for row in await s.execute(
                _linked(ws, Observation.operation_id, Observation.correlation_id)
                .where(Observation.process_id.in_(processes.take()))
                .where(or_(Link.id.is_(None), Link.method != "CORRELATION_ID"))
            ):
                operations.add([row.operation_id])
                correlations.add([row.correlation_id])
            rows = await s.execute(
                select(Observation, Link)
                .outerjoin(Link, Link.observation_id == Observation.id)
                .where(
                    Observation.workspace_id == ws,
                    Observation.process_ref.is_(None),
                    or_(Link.id.is_(None), Link.method != "MANUAL"),
                    or_(
                        Observation.operation_id.in_(operations.take()),
                        Observation.correlation_id.in_(correlations.take()),
                    ),
                )
            )
            named = set()
            for o, link in rows:
                found[o.id] = (o, link)
                named.add(o.operation_id)
                correlations.add([o.correlation_id])
                if link and link.method == "OPERATION_ID":
                    processes.add([o.process_id])
            operations.add(named)
            processes.add(
                await s.scalars(
                    _linked(ws, Observation.process_id).where(
                        Observation.operation_id.in_(named - {None}), Link.id.is_(None)
                    )
                )
            )
        return found

    async def _facts(self, concerned: Mapping[uuid.UUID, tuple[Observation, Link | None]]) -> linking.Facts:
        s, ws = self.session, self.workspace.id
        operations = {o.operation_id for o, _ in concerned.values() if o.operation_id}
        correlations = {o.correlation_id for o, _ in concerned.values() if o.correlation_id}
        facts = linking.Facts()
        ids: set[uuid.UUID] = set()
        rows = await s.execute(
            _linked(
                ws,
                Observation.source_id,
                Observation.operation_id,
                Observation.correlation_id,
                Observation.process_id,
                Link.id,
            ).where(
                or_(Link.id.is_(None), Link.method == "MANUAL"),
                or_(Observation.operation_id.in_(operations), Observation.correlation_id.in_(correlations)),
            )
        )
        for row in rows:
            by_hand = row.id is not None
            facts.add(row.process_id, row.source_id, row.operation_id, row.correlation_id, by_hand=by_hand)
            ids.add(row.process_id)

        # Partners are known from the messages of the process and from those that share its operations.
        own: set[tuple[uuid.UUID, uuid.UUID, str]] = set()
        inferred = []
        for row in await s.execute(
            _linked(
                ws,
                Observation.process_id,
                Observation.source_id,
                Observation.operation_id,
                Observation.sender_partner_key,
                Observation.receiver_partner_key,
                case((Link.id.is_not(None), Observation.id)).label("inferred"),
            ).where(Observation.process_id.in_(ids), or_(Link.id.is_(None), Link.method == "OPERATION_ID"))
        ):
            if row.inferred is not None:
                inferred.append(row)
                continue
            own.add((row.process_id, row.source_id, row.operation_id))
            facts.partners[row.process_id] |= _named_partners(row)
        for row in inferred:
            # The concerned messages themselves are decided again and add their partners then.
            if row.inferred not in concerned and (row.process_id, row.source_id, row.operation_id) in own:
                facts.partners[row.process_id] |= _named_partners(row)
        return facts

    def _create_process(self, o: Observation) -> None:
        assert o.process_ref
        assert o.process_type
        process = Process(
            id=uuid.uuid4(),
            workspace_id=o.workspace_id,
            process_key=o.process_ref,
            process_type=o.process_type,
            business_status="NEW",
            technical_status=o.technical_status,
            current_step=o.step,
            source_id=o.source_id,
            interface_id=o.interface_id,
            sender_partner_id=self.partners.get(o.sender_partner_key or ""),
            receiver_partner_id=self.partners.get(o.receiver_partner_key or ""),
            started_at=o.occurred_at,
            last_event_at=o.occurred_at,
        )
        self.session.add(process)
        self.processes[o.process_ref] = process


class _Reach[T]:
    """Ids found so far, and those of them whose messages were not read yet."""

    def __init__(self) -> None:
        self.known: set[T] = set()
        self.unread: set[T] = set()

    def add(self, ids: Iterable[T | None]) -> None:
        new = {i for i in ids if i is not None} - self.known
        self.known |= new
        self.unread |= new

    def take(self) -> set[T]:
        taken, self.unread = self.unread, set()
        return taken


def _linked(workspace_id: uuid.UUID, *columns: Any) -> Select[Any]:
    """Distinct values of linked observations. Without a ``Link`` the source itself named the process."""
    return (
        select(*columns)
        .outerjoin(Link, Link.observation_id == Observation.id)
        .where(Observation.workspace_id == workspace_id, Observation.link_state == LinkState.LINKED)
        .distinct()
    )


def _named_partners(row: Any) -> set[str]:
    return {key for key in (row.sender_partner_key, row.receiver_partner_key) if key}


def _unassigned(o: Observation) -> linking.Unassigned:
    return linking.Unassigned(
        o.id, o.source_id, o.operation_id, o.correlation_id, frozenset(_named_partners(o))
    )


async def _register_references(session: AsyncSession, rows: Sequence[InboxEvent]) -> None:
    """Interfaces and partners that only the events name. Their key serves as name, roles are never guessed.

    The direction of an interface is the one of its requests; a reply travels the other way.
    """
    interfaces: dict[str, dict[str, Any]] = {}
    partners: dict[str, dict[str, Any]] = {}
    for row in rows:
        p = row.payload
        scope = {"workspace_id": row.workspace_id}
        step = STEPS.get(p["step"])
        if key := p["interface_id"]:
            entry = interfaces.setdefault(
                key,
                {
                    **scope,
                    "id": uuid.uuid4(),
                    "interface_key": key,
                    "name": key,
                    "source_id": row.source_id,
                    "sender_role": None,
                    "receiver_role": None,
                },
            )
            if step and step.kind is StepKind.REQUEST:
                entry["sender_role"] = entry["sender_role"] or p["sender_role"]
                entry["receiver_role"] = entry["receiver_role"] or p["receiver_role"]
        for side in ("sender", "receiver"):
            if key := p[f"{side}_partner_id"]:
                partner = partners.setdefault(
                    key, {**scope, "id": uuid.uuid4(), "partner_key": key, "name": key, "role": None}
                )
                partner["role"] = partner["role"] or p[f"{side}_role"]
    if interfaces:
        new = insert(Interface).values(list(interfaces.values()))
        await session.execute(
            new.on_conflict_do_update(
                index_elements=["workspace_id", "interface_key"],
                set_={
                    "sender_role": func.coalesce(Interface.sender_role, new.excluded.sender_role),
                    "receiver_role": func.coalesce(Interface.receiver_role, new.excluded.receiver_role),
                },
                where=or_(Interface.sender_role.is_(None), Interface.receiver_role.is_(None)),
            )
        )
    if partners:
        added = insert(Partner).values(list(partners.values()))
        await session.execute(
            added.on_conflict_do_update(
                index_elements=["workspace_id", "partner_key"],
                set_={"role": added.excluded.role},
                where=Partner.role.is_(None),
            )
        )


async def _key_map(session: AsyncSession, key: Any, value: Any, condition: Any) -> dict[str, uuid.UUID]:
    return {k: v for k, v in await session.execute(select(key, value).where(condition))}


def _observation(row: InboxEvent, interfaces: dict[str, uuid.UUID]) -> Observation:
    p = row.payload
    return Observation(
        id=uuid.uuid4(),
        workspace_id=row.workspace_id,
        inbox_id=row.id,
        source_id=row.source_id,
        interface_id=interfaces.get(p["interface_id"] or ""),
        event_id=row.event_id,
        message_id=p["message_id"],
        operation_id=p["operation_id"],
        correlation_id=p["correlation_id"],
        process_ref=p["process_id"],
        process_type=p["process_type"],
        step=p["step"],
        sender_role=p["sender_role"],
        receiver_role=p["receiver_role"],
        sender_partner_key=p["sender_partner_id"],
        receiver_partner_key=p["receiver_partner_id"],
        occurred_at=datetime.fromisoformat(p["occurred_at"]),
        received_at=row.received_at,
        source_version=p["source_version"],
        message_version=p["message_version"],
        technical_status=p["technical_status"],
        raw_status=p["raw_status"],
        business_outcome=p["business_outcome"],
        http_status=p["http_status"],
        error_code=p["error_code"],
        error_text=p["error"],
        malo_id_present=p["malo_id_present"],
        melo_id_present=p["melo_id_present"],
        attempt_no=p["attempt_no"],
        link_state=LinkState.PENDING,
        version=1,
    )


def to_obs(o: Observation) -> Obs:
    return Obs(
        event_id=o.event_id,
        step=o.step,
        occurred_at=o.occurred_at,
        technical_status=TechnicalStatus(o.technical_status),
        operation_id=o.operation_id,
        message_id=o.message_id,
        source_version=o.source_version,
        business_outcome=BusinessOutcome(o.business_outcome) if o.business_outcome else None,
        http_status=o.http_status,
        error_code=o.error_code,
        malo_id_present=o.malo_id_present,
        melo_id_present=o.melo_id_present,
        attempt_no=o.attempt_no,
    )


async def rebuild_messages(
    session: AsyncSession, workspace: Workspace, keys: Iterable[tuple[uuid.UUID, str]]
) -> None:
    keys = set(keys)
    if not keys:
        return
    ids = {message_id for _, message_id in keys}
    grouped: dict[tuple[uuid.UUID, str], list[Observation]] = defaultdict(list)
    for o in await session.scalars(
        select(Observation).where(Observation.workspace_id == workspace.id, Observation.message_id.in_(ids))
    ):
        if o.message_id and (o.source_id, o.message_id) in keys:
            grouped[(o.source_id, o.message_id)].append(o)
    stored = {
        (m.source_id, m.message_id): m
        for m in await session.scalars(
            select(Message).where(Message.workspace_id == workspace.id, Message.message_id.in_(ids))
        )
    }
    for key, observations in grouped.items():
        observations.sort(key=lambda o: to_obs(o).sort_key)
        first, last = observations[0], observations[-1]
        message = stored.get(key)
        if message is None:
            message = Message(id=uuid.uuid4(), workspace_id=workspace.id, source_id=key[0], message_id=key[1])
            session.add(message)
        message.process_id = next((o.process_id for o in reversed(observations) if o.process_id), None)
        message.interface_id = last.interface_id
        message.operation_id = last.operation_id
        message.step = last.step
        message.sender_role, message.receiver_role = last.sender_role, last.receiver_role
        message.technical_status = last.technical_status
        message.business_outcome = last.business_outcome
        message.http_status, message.error_code = last.http_status, last.error_code
        message.attempt_no, message.message_version = last.attempt_no, last.message_version
        message.first_observed_at, message.last_observed_at = first.occurred_at, last.occurred_at
        message.observation_count = len(observations)
        message.needs_review = has_status_tie([to_obs(o) for o in observations])
        audit.publish(session, workspace.id, "message", message.id)
    await session.flush()


async def load_policies(session: AsyncSession, workspace_id: uuid.UUID) -> PolicyAt:
    versions = [
        (
            row.valid_from,
            Policy(
                version_id=row.id,
                warn_after=timedelta(seconds=row.warn_after_seconds),
                breach_after=timedelta(seconds=row.breach_after_seconds),
                escalate_after=timedelta(seconds=row.escalate_after_seconds),
            ),
        )
        for row in await session.scalars(
            select(PolicyVersion)
            .where(PolicyVersion.workspace_id == workspace_id)
            .order_by(PolicyVersion.valid_from, PolicyVersion.version)
        )
    ]

    def policy_at(moment: datetime) -> Policy:
        """The version in force when the wait started. Later versions never re-judge old steps."""
        chosen = versions[0][1]
        for valid_from, policy in versions:
            if valid_from <= moment:
                chosen = policy
        return chosen

    return policy_at


async def rebuild(session: AsyncSession, workspace: Workspace, process_ids: Iterable[uuid.UUID]) -> None:
    ids = sorted(set(process_ids))
    if not ids:
        return
    now = workspace_now(workspace)
    policy_at = await load_policies(session, workspace.id)
    processes = list(
        await session.scalars(
            select(Process).where(Process.id.in_(ids)).order_by(Process.process_key).with_for_update()
        )
    )
    seen_until = await horizons(session, workspace.id)
    reply_sources = await _ReplySources.load(session, workspace.id)
    observations = await _group(session, Observation, Observation.process_id, ids)
    await _adopt_conflicts(session, workspace, processes)
    deadlines = await _group(session, Deadline, Deadline.process_id, ids)
    steps = await _group(session, ProcessStep, ProcessStep.process_id, ids)
    stored_incidents: dict[uuid.UUID, list[Incident]] = defaultdict(list)
    for incident in await session.scalars(
        select(Incident).where(Incident.process_id.in_(ids)).with_for_update()
    ):
        assert incident.process_id
        stored_incidents[incident.process_id].append(incident)

    for process in processes:
        process.observed_by = reply_sources.of(process, observations[process.id])
        view = project(
            ProcessType(process.process_type),
            [to_obs(o) for o in observations[process.id]],
            now=now,
            observed_until=min(seen_until[source_id] for source_id in process.observed_by),
            # What was proven once stays proven: a new backlog does not make an old breach doubtful again.
            proven={d.start_event_id: d.breached_at for d in deadlines[process.id] if d.breached_at},
            policy_at=policy_at,
        )
        _apply_view(process, view)
        await _sync_steps(session, process, view, steps[process.id])
        _sync_deadlines(session, workspace, process, view, deadlines[process.id], now)
        await incidents.reconcile_process(
            session, workspace, process, view, stored_incidents[process.id], now
        )
        audit.publish(session, workspace.id, "process", process.id)
    await session.flush()


@dataclass(frozen=True)
class _ReplySources:
    """Which sources have to be readable before a missing reply may be called missing.

    A reply can come through another source than its request. A source counts as soon as it has delivered
    this reply step for a process of the same opening source. File imports do not count, because they are
    not read continuously. The very first reply of a new source cannot be foreseen.
    """

    by_step: dict[tuple[uuid.UUID, str], set[uuid.UUID]]
    files: set[uuid.UUID]

    @classmethod
    async def load(cls, session: AsyncSession, workspace_id: uuid.UUID) -> "_ReplySources":
        files = set(
            await session.scalars(
                select(Source.id).where(Source.workspace_id == workspace_id, Source.adapter == "jsonl")
            )
        )
        by_step: dict[tuple[uuid.UUID, str], set[uuid.UUID]] = defaultdict(set)
        rows = await session.execute(
            select(Process.source_id, Observation.step, Observation.source_id)
            .join(Process, Process.id == Observation.process_id)
            .where(Observation.workspace_id == workspace_id, Observation.source_id != Process.source_id)
            .distinct()
        )
        for opened_by, step, delivered_by in rows:
            by_step[(opened_by, step)].add(delivered_by)
        return cls(by_step, files)

    def of(self, process: Process, observations: Sequence[Observation]) -> list[uuid.UUID]:
        found: set[uuid.UUID] = set()
        for o in observations:
            step = STEPS.get(o.step)
            if step and step.kind is StepKind.REPLY:
                found.add(o.source_id)
            elif step and step.reply_step:
                found |= self.by_step.get((process.source_id, step.reply_step), set())
        return sorted({process.source_id, *(found - self.files)})


async def _adopt_conflicts(session: AsyncSession, workspace: Workspace, processes: list[Process]) -> None:
    """A conflict can be reported before its event is linked; attach the incident as soon as it is."""
    by_id = {process.id: process for process in processes}
    rows = await session.execute(
        select(Incident, Observation.process_id)
        .join(
            Observation,
            Incident.aggregation_key
            == func.concat("conflict:", Observation.source_id, ":", Observation.event_id),
        )
        .where(
            Incident.workspace_id == workspace.id,
            Incident.process_id.is_(None),
            Incident.rule_code == "EVENT_CONFLICT",
            Observation.process_id.in_(by_id),
        )
    )
    for incident, process_id in rows:
        assert process_id is not None
        incident.process_id = process_id
        incident.interface_id = by_id[process_id].interface_id
        incident.version += 1


async def _group(
    session: AsyncSession, model: Any, column: Any, ids: list[uuid.UUID]
) -> dict[Any, list[Any]]:
    grouped: dict[Any, list[Any]] = defaultdict(list)
    for row in await session.scalars(select(model).where(column.in_(ids))):
        grouped[row.process_id].append(row)
    return grouped


def _apply_view(process: Process, view: ProcessView) -> None:
    for name in (
        "business_status",
        "technical_status",
        "current_step",
        "started_at",
        "last_event_at",
        "completed_at",
        "waiting_since",
        "source_retry_count",
        "last_http_status",
        "last_error_code",
        "malo_id_known",
        "needs_review",
    ):
        setattr(process, name, getattr(view, name))
    process.version = (process.version or 0) + 1


async def _sync_steps(
    session: AsyncSession, process: Process, view: ProcessView, stored: list[ProcessStep]
) -> None:
    by_operation = {row.operation_id: row for row in stored}
    for operation in view.operations:
        row = by_operation.pop(operation.operation_id, None)
        if row is None:
            row = ProcessStep(
                workspace_id=process.workspace_id,
                process_id=process.id,
                operation_id=operation.operation_id,
            )
            session.add(row)
        for name in ("step", "state", "attempts", "started_at", "last_event_at", "ended_at"):
            setattr(row, name, getattr(operation, name))
    for row in by_operation.values():
        await session.delete(row)  # its events belong to another operation now


def _sync_deadlines(
    session: AsyncSession,
    workspace: Workspace,
    process: Process,
    view: ProcessView,
    stored: list[Deadline],
    now: datetime,
) -> None:
    by_key = {(row.operation_id, row.start_event_id): row for row in stored}
    for deadline in view.deadlines:
        row = by_key.pop((deadline.operation_id, deadline.start_event_id), None)
        if row is None:
            row = Deadline(workspace_id=process.workspace_id, process_id=process.id, state="")
            session.add(row)
        elif row.breached_at and not deadline.breached_at:
            in_time = deadline.state is DeadlineState.MET
            _record_revision(session, workspace, process, now, deadline.reply_event_id if in_time else None)
        for name in (
            "operation_id",
            "step",
            "start_event_id",
            "started_at",
            "warn_at",
            "breach_at",
            "state",
            "policy_version_id",
            "breached_at",
            "reply_event_id",
            "resolved_at",
        ):
            setattr(row, name, getattr(deadline, name))
    for row in by_key.values():
        if row.breached_at:
            _record_revision(session, workspace, process, now, None)
        # Also if it was met: the time belongs to another wait now and must not count twice.
        row.state, row.breached_at, row.reply_event_id = DeadlineState.CANCELLED, None, None


def _record_revision(
    session: AsyncSession, workspace: Workspace, process: Process, now: datetime, reply: str | None
) -> None:
    audit.record(
        session,
        workspace.id,
        audit.SYSTEM,
        "deadline.breach_revised",
        "process",
        process.process_key,
        now,
        reply=reply,
        reason="Die Antwort war fristgerecht und ist nur verspätet eingegangen."
        if reply
        else "Diese Wartezeit besteht nach den aktuellen Meldungen nicht.",
    )


async def due_process_ids(session: AsyncSession, workspace: Workspace, limit: int = 500) -> list[uuid.UUID]:
    """Processes whose deadline state changes at the current workspace time."""
    now = workspace_now(workspace)
    seen_until = await horizons(session, workspace.id)
    pending = (*OPEN_DEADLINES, DeadlineState.BREACHED)
    groups = await session.scalars(
        select(Process.observed_by)
        .join(Deadline, Deadline.process_id == Process.id)
        .where(Process.workspace_id == workspace.id, Deadline.state.in_(pending))
        .distinct()
    )
    escalates_at = Deadline.started_at + func.make_interval(
        0, 0, 0, 0, 0, 0, PolicyVersion.escalate_after_seconds
    )
    not_escalated = (
        select(Incident.id)
        .where(
            Incident.process_id == Deadline.process_id,
            Incident.operation_id == Deadline.operation_id,
            Incident.status.in_(ACTIVE_INCIDENT_STATUSES),
            Incident.escalated.is_(False),
            func.concat("deadline:", Deadline.start_event_id) == any_(Incident.occurrence_ids),
        )
        .exists()
    )
    due: list[uuid.UUID] = []
    for observed_by in groups.all():
        seen = min([now, *(seen_until[source_id] for source_id in observed_by)])
        rows = await session.scalars(
            select(Deadline.process_id)
            .join(Process, Process.id == Deadline.process_id)
            .join(PolicyVersion, PolicyVersion.id == Deadline.policy_version_id)
            .where(
                Process.workspace_id == workspace.id,
                Process.observed_by == observed_by,
                or_(
                    and_(Deadline.state == DeadlineState.RUNNING, Deadline.warn_at <= seen),
                    and_(
                        Deadline.state.in_((DeadlineState.RUNNING, DeadlineState.WARNING)),
                        Deadline.breach_at <= now,
                    ),
                    and_(Deadline.state == DeadlineState.OBSERVATION_GAP, Deadline.breach_at <= seen),
                    and_(Deadline.state == DeadlineState.BREACHED, escalates_at <= seen, not_escalated),
                ),
            )
            .distinct()
            .limit(limit)
        )
        due.extend(rows)
    return due[:limit]


async def evaluate_deadlines(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    workspace = await lock_workspace(session, workspace_id)
    ids = await due_process_ids(session, workspace)
    await rebuild(session, workspace, ids)
    for source in await session.scalars(select(Source).where(Source.workspace_id == workspace.id)):
        for incident in await incidents.active_source_incidents(session, source):
            if incident.recovered_at is None:
                await incidents.refresh_affected(session, incident, source)
    return len(ids)


async def link_manually(
    session: AsyncSession,
    workspace: Workspace,
    observation: Observation,
    process: Process,
    *,
    reason: str,
    actor: audit.Actor,
) -> None:
    now = workspace_now(workspace)
    reason = redact_text(reason) or ""
    observation.process_id = process.id
    observation.link_state = LinkState.LINKED
    observation.link_reason = reason
    observation.version += 1
    session.add(
        Link(
            workspace_id=workspace.id,
            observation_id=observation.id,
            process_id=process.id,
            method="MANUAL",
            reason=reason,
            created_by=actor.id,
            created_at=now,
        )
    )
    audit.record(
        session,
        workspace.id,
        actor,
        "observation.linked",
        "process",
        process.process_key,
        now,
        event_id=observation.event_id,
        reason=reason,
    )
    await session.flush()
    correlator = _Correlator(session, workspace)
    await correlator.follow(observation)
    await rebuild_messages(session, workspace, correlator.message_keys)
    await rebuild(session, workspace, correlator.touched)


async def _handle_conflict(session: AsyncSession, workspace: Workspace, inbox_id: uuid.UUID) -> None:
    inbox = await session.get_one(InboxEvent, inbox_id)
    process = await session.scalar(
        select(Process)
        .join(Observation, Observation.process_id == Process.id)
        .where(Observation.inbox_id == inbox_id)
    )
    for version in await session.scalars(
        select(Quarantine).where(Quarantine.inbox_id == inbox_id).order_by(Quarantine.received_at)
    ):
        await incidents.raise_conflict(
            session,
            workspace,
            source_id=inbox.source_id,
            event_id=inbox.event_id,
            process=process,
            occurrence=Occurrence(f"quarantine:{version.payload_hash[:16]}", version.received_at),
            now=workspace_now(workspace),
        )
