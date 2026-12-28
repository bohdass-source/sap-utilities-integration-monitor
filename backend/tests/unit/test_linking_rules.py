"""The layers of the linking rules, without a database."""

import uuid

from app.domain.enums import LinkState
from app.domain.linking import Facts, Unassigned, decide

SOURCE, OTHER_SOURCE, A, B = (uuid.uuid4() for _ in range(4))


def message(
    operation: str | None = None, correlation: str | None = None, *partners: str, source: uuid.UUID = SOURCE
) -> Unassigned:
    return Unassigned(uuid.uuid4(), source, operation, correlation, frozenset(partners))


def answer(facts: Facts, *messages: Unassigned) -> list[uuid.UUID | LinkState]:
    decisions = decide(facts, messages)
    return [decisions[m.id].process_id or decisions[m.id].state for m in messages]


def two_processes(correlation: str = "C") -> Facts:
    facts = Facts()
    facts.add(A, SOURCE, "OP-A", correlation, by_hand=False)
    facts.add(B, SOURCE, "OP-B", correlation, by_hand=False)
    return facts


def test_operation_decides_before_the_correlation() -> None:
    assert answer(two_processes(), message("OP-A", "C"), message(None, "C")) == [A, LinkState.AMBIGUOUS]


def test_operation_id_is_only_valid_within_its_source() -> None:
    assert answer(two_processes(), message("OP-A", source=OTHER_SOURCE)) == [LinkState.PENDING]


def test_message_that_follows_from_its_operation_explains_its_correlation_id() -> None:
    assert answer(two_processes(), message(None, "D"), message("OP-A", "D")) == [A, A]


def test_conclusion_from_a_correlation_id_explains_no_other_one() -> None:
    facts = Facts()
    facts.add(A, SOURCE, "OP-A", "C", by_hand=False)
    messages = message("NB-7", "C"), message("NB-7", "E"), message(None, "E")
    assert answer(facts, *messages) == [A, A, LinkState.PENDING]


def test_operation_of_the_partner_never_outlives_what_it_rests_on() -> None:
    messages = message("NB-7", "C"), message("NB-7", None)
    assert answer(two_processes(), *messages) == [LinkState.AMBIGUOUS, LinkState.PENDING]


def test_counter_of_the_partner_does_not_mix_two_processes() -> None:
    facts = Facts()
    facts.add(A, SOURCE, "OP-A", "C-A", by_hand=False)
    facts.add(B, SOURCE, "OP-B", "C-B", by_hand=False)
    assert answer(facts, message("1", "C-A"), message("1", "C-B")) == [A, B]


def test_operation_id_used_by_two_processes_needs_the_correlation_id() -> None:
    facts = Facts()
    facts.add(A, SOURCE, "1", "C-A", by_hand=False)
    facts.add(B, SOURCE, "1", "C-B", by_hand=False)
    assert answer(facts, message("1", "C-A"), message("1")) == [A, LinkState.AMBIGUOUS]


def test_manual_link_counts_only_where_nothing_else_is_known() -> None:
    facts = Facts()
    facts.add(A, SOURCE, "OP-A", "C", by_hand=False)
    facts.add(B, SOURCE, "OP-A", "C", by_hand=True)
    facts.add(B, SOURCE, "OP-H", "H", by_hand=True)
    messages = message("OP-A"), message(None, "C"), message("OP-H"), message(None, "H")
    assert answer(facts, *messages) == [A, A, B, B]


def test_ids_of_different_processes_need_a_person() -> None:
    facts = Facts()
    facts.add(A, SOURCE, "1", None, by_hand=False)
    facts.add(B, SOURCE, "1", None, by_hand=False)
    facts.add(uuid.uuid4(), SOURCE, None, "C", by_hand=False)
    reply = message("1", "C")
    decision = decide(facts, [reply])[reply.id]
    assert decision.state is LinkState.AMBIGUOUS
    assert decision.reason == "Operation und Korrelation gehören zu verschiedenen Vorgängen."
