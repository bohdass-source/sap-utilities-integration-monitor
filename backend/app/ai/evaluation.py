"""Measures the runbook search on fixed questions. The known answers come from a file, not from the search."""

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import embeddings
from app.ai.retrieval import search_runbooks
from app.core.config import get_settings
from app.persistence.models import Runbook


@dataclass(frozen=True)
class Metrics:
    questions_with_answer: int
    hit_at_1: float
    hit_at_3: float
    questions_without_answer: int
    correct_refusals: float
    links: int
    valid_links: float  # exists and was valid at the time of the question; says nothing about relevance


async def evaluate(
    session: AsyncSession, *, as_of: datetime, split: str, semantic: bool
) -> tuple[Metrics, list[dict[str, Any]]]:
    path = get_settings().fixtures_dir / "eval" / "runbook_questions.json"
    questions = [q for q in json.loads(path.read_text(encoding="utf-8")) if q["split"] == split]
    vectors: list[list[float] | None] = [None] * len(questions)
    if semantic:
        vectors = list(await embeddings.embed([q["question"] for q in questions]))
    allowed = {
        (code, version)
        for code, version in await session.execute(
            select(Runbook.code, Runbook.version).where(Runbook.valid_from <= as_of)
        )
    }
    first = third = refused = links = valid = 0
    failures = []
    for question, vector in zip(questions, vectors, strict=True):
        hits = await search_runbooks(session, question["question"], as_of=as_of, vector=vector)
        codes = [hit.id for hit in hits]
        links += len(hits)
        valid += sum((hit.id, hit.version) in allowed for hit in hits)
        expected = set(question["expected"])
        first += bool(expected & set(codes[:1]))
        good = bool(expected & set(codes)) if expected else not codes
        third += bool(expected) and good
        refused += not expected and good
        if not good:
            failures.append({**question, "found": codes})
    answered = sum(bool(q["expected"]) for q in questions)
    empty = len(questions) - answered
    metrics = Metrics(
        answered,
        round(first / answered, 3),
        round(third / answered, 3),
        empty,
        round(refused / empty, 3),
        links,
        round(valid / links, 3) if links else 1.0,
    )
    return metrics, failures


def as_json(metrics: Metrics, failures: list[dict[str, Any]]) -> str:
    return json.dumps({**asdict(metrics), "failures": failures}, ensure_ascii=False, indent=1)
