"""Which process a message without a process reference belongs to.

The answer follows from the set of known facts alone, never from the order in which they arrived. It is found
in layers, and no layer uses a conclusion of its own or of a later one:

1. facts: messages that name their process, and links made by a person,
2. messages whose operation belongs to exactly one process according to the facts,
3. messages whose correlation id leads to exactly one process according to 1 and 2,
4. messages that share an operation, unknown so far, with a message of layer 3.
"""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from app.domain.enums import LinkState

Operation = tuple[uuid.UUID, str]  # an operation id is only valid within its source
Processes = defaultdict[str, set[uuid.UUID]]


def _operations() -> defaultdict[Operation, set[uuid.UUID]]:
    return defaultdict(set)


def _references() -> Processes:
    return defaultdict(set)


@dataclass(frozen=True)
class Unassigned:
    id: uuid.UUID
    source_id: uuid.UUID
    operation_id: str | None
    correlation_id: str | None
    partners: frozenset[str]

    @property
    def operation(self) -> Operation | None:
        return (self.source_id, self.operation_id) if self.operation_id else None


@dataclass(frozen=True)
class Decision:
    state: LinkState
    process_id: uuid.UUID | None = None
    method: str | None = None
    reason: str | None = None


@dataclass
class Facts:
    """What is known without any inference.

    A person may assign a foreign message with the same ids. That does not make an id a shared one, so facts
    from manual links count only where nothing else is known, and their partners do not count at all.
    """

    operations: defaultdict[Operation, set[uuid.UUID]] = field(default_factory=_operations)
    operations_by_hand: defaultdict[Operation, set[uuid.UUID]] = field(default_factory=_operations)
    correlations: Processes = field(default_factory=_references)
    correlations_by_hand: Processes = field(default_factory=_references)
    partners: defaultdict[uuid.UUID, set[str]] = field(default_factory=lambda: defaultdict(set))

    def add(
        self,
        process_id: uuid.UUID,
        source_id: uuid.UUID,
        operation_id: str | None,
        correlation_id: str | None,
        *,
        by_hand: bool,
    ) -> None:
        if operation_id:
            operations = self.operations_by_hand if by_hand else self.operations
            operations[(source_id, operation_id)].add(process_id)
        if correlation_id:
            (self.correlations_by_hand if by_hand else self.correlations)[correlation_id].add(process_id)


def decide(facts: Facts, messages: Sequence[Unassigned]) -> dict[uuid.UUID, Decision]:
    """``facts`` gains what follows from the operations. Every message gets a decision."""
    decisions: dict[uuid.UUID, Decision] = {}
    # Collected first, because a decision of this layer must not see another one of the same layer.
    certain = [(message, process_id) for message in messages if (process_id := _by_operation(facts, message))]
    for message, process_id in certain:
        decisions[message.id] = Decision(LinkState.LINKED, process_id, "OPERATION_ID")
        by_hand = message.operation not in facts.operations
        facts.add(process_id, message.source_id, None, message.correlation_id, by_hand=by_hand)
        if not by_hand:
            facts.partners[process_id] |= message.partners

    rest = [message for message in messages if message.id not in decisions]
    own = {message.id: _by_correlation(facts, message) for message in rest}
    siblings: dict[Operation, set[uuid.UUID]] = defaultdict(set)
    for message in rest:
        candidates = own[message.id]
        if message.operation and not _named(facts, message) and candidates and len(candidates) == 1:
            siblings[message.operation] |= candidates
    for message in rest:
        decisions[message.id] = _conclude(message, own[message.id], siblings)
    return decisions


def _by_operation(facts: Facts, message: Unassigned) -> uuid.UUID | None:
    candidates = _named(facts, message)
    return next(iter(candidates)) if len(candidates) == 1 else None


def _named(facts: Facts, message: Unassigned) -> set[uuid.UUID]:
    if message.operation is None:
        return set()
    return facts.operations.get(message.operation) or facts.operations_by_hand.get(message.operation, set())


def _by_correlation(facts: Facts, message: Unassigned) -> set[uuid.UUID] | None:
    """Processes that fit, or None if nothing is known about the references of the message."""
    reference = message.correlation_id or ""
    known = facts.correlations.get(reference) or facts.correlations_by_hand.get(reference)
    several = _named(facts, message)  # two processes use this operation id
    if several:
        known = known & several if known else several
    if not known:
        return None
    return {p for p in known if not _contradicts(message.partners, facts.partners.get(p, set()))}


def _contradicts(named: frozenset[str], known: set[str]) -> bool:
    """Different systems may use the same correlation id, so known partners must not contradict it."""
    if not known or not named:
        return False
    return not named <= known if len(known) > 1 else named.isdisjoint(known)


def _conclude(
    message: Unassigned, own: set[uuid.UUID] | None, siblings: Mapping[Operation, set[uuid.UUID]]
) -> Decision:
    same_operation = siblings.get(message.operation, set()) if message.operation else set()
    candidates = own
    if own is None:
        candidates = same_operation or None
    elif len(own) > 1 and len(own & same_operation) == 1:
        candidates = own & same_operation
    if candidates is None:
        if message.operation_id or message.correlation_id:
            return Decision(LinkState.PENDING, reason="Zu der Referenz gibt es noch keinen Vorgang.")
        return Decision(LinkState.AMBIGUOUS, reason="Die Meldung enthält keine auswertbare Referenz.")
    if not candidates:
        return Decision(LinkState.AMBIGUOUS, reason="Die Partnerangaben widersprechen dem Vorgang.")
    if len(candidates) > 1:
        return Decision(LinkState.AMBIGUOUS, reason=f"Die Referenz passt zu {len(candidates)} Vorgängen.")
    return Decision(LinkState.LINKED, next(iter(candidates)), "CORRELATION_ID")
