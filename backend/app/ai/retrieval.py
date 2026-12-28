"""Local search over runbooks, the de-identified archive and closed incidents of the same workspace.

Scope and time are filtered before ranking: no other tenant or team, no future decision, not the current case.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, and_, any_, cast, func, intersect, literal, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.domain.enums import IncidentStatus, ResolutionKind
from app.persistence.models import HistoricalIncident, Incident, Runbook
from app.services.queries import Scope

CANDIDATES = 20
SOLVED_DE = "Die Ursache wurde behoben. Die dokumentierte Lösung steht in der Störung."
# Both limits decide when "no runbook" is the honest answer. They were chosen on the calibration part of
# fixtures/eval/runbook_questions.json; docs/ai.md reports the result on the other part.
MIN_COVERAGE = 1 / 3  # share of the words of the question that must occur in the runbook
MAX_DISTANCE = 0.47  # cosine distance, valid for bge-m3 only


@dataclass(frozen=True)
class Hit:
    kind: str  # RUNBOOK | ARCHIVE | INCIDENT
    id: str
    title: str
    excerpt: str
    version: int | None
    score: float


async def valid_runbook(session: AsyncSession, code: str, as_of: datetime) -> Runbook | None:
    return await session.scalar(
        select(Runbook)
        .where(Runbook.code == code, Runbook.valid_from <= as_of)
        .order_by(Runbook.version.desc())
        .limit(1)
    )


async def _tsquery(session: AsyncSession, text: str) -> str:
    """German full-text query in which any matching word counts; ranking prefers documents with more.

    The words are stemmed already. The result must be cast and not parsed, which would stem them again.
    """
    parsed = await session.scalar(select(func.plainto_tsquery("german", text)))
    return str(parsed or "").replace("&", "|").replace("<->", "|")


async def search_runbooks(
    session: AsyncSession,
    text: str,
    *,
    as_of: datetime,
    limit: int = 3,
    rule_code: str | None = None,
    vector: list[float] | None = None,
) -> list[Hit]:
    """Runbooks of a known rule come first, then the best text and, with a vector, meaning matches."""
    newer = aliased(Runbook)
    valid = and_(
        Runbook.valid_from <= as_of,
        ~select(newer.id)
        .where(newer.code == Runbook.code, newer.version > Runbook.version, newer.valid_from <= as_of)
        .exists(),
    )
    linked = literal(rule_code) == any_(Runbook.rule_codes) if rule_code else literal(False)
    scores: dict[uuid.UUID, float] = defaultdict(float)
    found: dict[uuid.UUID, Runbook] = {}
    for row in await session.scalars(select(Runbook).where(valid, linked).order_by(Runbook.code)):
        found[row.id] = row
        scores[row.id] += 1.0
    rankings = [await _by_text(session, text, valid)]
    if vector is not None:
        rankings.append(await _by_meaning(session, vector, valid))
    for ranking in rankings:
        # Reciprocal rank fusion: the two scores have no common scale, the two orders do.
        for position, row in enumerate(ranking, start=1):
            found[row.id] = row
            scores[row.id] += 1 / (60 + position)
    best = sorted(found.values(), key=lambda r: (-scores[r.id], r.code))[:limit]
    return [
        Hit("RUNBOOK", r.code, r.title, _shorten(r.symptom), r.version, round(scores[r.id], 4)) for r in best
    ]


async def _by_text(session: AsyncSession, text: str, valid: ColumnElement[bool]) -> list[Runbook]:
    query = await _tsquery(session, text)
    if not query:
        return []
    parsed = cast(query, TSQUERY)
    words = func.tsvector_to_array(func.to_tsvector("german", text))
    shared = func.array(
        intersect(
            select(func.unnest(func.tsvector_to_array(Runbook.search))).correlate(Runbook),
            select(func.unnest(words)),
        ).scalar_subquery()
    )
    rows = await session.scalars(
        select(Runbook)
        .where(
            valid,
            Runbook.search.bool_op("@@")(parsed),
            func.cardinality(shared) >= func.cardinality(words) * MIN_COVERAGE,
        )
        .order_by(func.ts_rank_cd(Runbook.search, parsed, 1).desc(), Runbook.code)
        .limit(CANDIDATES)
    )
    return list(rows)


async def _by_meaning(
    session: AsyncSession, vector: list[float], valid: ColumnElement[bool]
) -> list[Runbook]:
    distance = Runbook.embedding.cosine_distance(vector)
    rows = await session.scalars(
        select(Runbook)
        .where(valid, Runbook.embedding.is_not(None), distance <= MAX_DISTANCE)
        .order_by(distance, Runbook.code)
        .limit(CANDIDATES)
    )
    return list(rows)


async def search_similar(
    session: AsyncSession,
    scope: Scope,
    text: str,
    *,
    as_of: datetime,
    rule_code: str | None,
    exclude: uuid.UUID | None = None,
    limit: int = 3,
) -> list[Hit]:
    hits: list[Hit] = []
    if rule_code:
        closed = await session.scalars(
            select(Incident)
            .where(
                scope.incidents(),
                Incident.rule_code == rule_code,
                Incident.status == IncidentStatus.CLOSED,
                Incident.resolution_kind == ResolutionKind.FIXED,
                Incident.ended_at <= as_of,
                Incident.id != (exclude or uuid.UUID(int=0)),
            )
            .order_by(Incident.ended_at.desc())
            .limit(limit)
        )
        # The resolution is free text of a person. It may name people, so it is not quoted here.
        hits = [Hit("INCIDENT", i.incident_key, i.title, SOLVED_DE, None, 1.0) for i in closed]
    query = await _tsquery(session, text)
    if len(hits) < limit and query:
        parsed = cast(query, TSQUERY)
        rank = func.ts_rank_cd(HistoricalIncident.search, parsed, 1)
        same_code = HistoricalIncident.rule_code == (rule_code or "")
        rows = await session.execute(
            select(HistoricalIncident, rank)
            .where(
                HistoricalIncident.workspace_id == scope.workspace_id,
                HistoricalIncident.closed_at <= as_of,
                # A shared word is not similarity: with a known cause only the same cause counts.
                same_code if rule_code else HistoricalIncident.search.bool_op("@@")(parsed),
            )
            .order_by(rank.desc(), HistoricalIncident.archive_key)
            .limit(limit - len(hits))
        )
        hits += [
            Hit("ARCHIVE", r.archive_key, r.title, _shorten(r.solution), None, float(score))
            for r, score in rows
        ]
    return hits


def _shorten(text: str, limit: int = 220) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + " …"
