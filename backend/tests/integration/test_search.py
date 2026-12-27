"""Runbook search: limits, optional embeddings with a local double, and the fixed evaluation questions."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update

from app import cli
from app.ai import embeddings
from app.ai.evaluation import evaluate
from app.ai.providers import ProviderError
from app.ai.retrieval import search_runbooks
from app.core.config import ROOT, get_settings
from app.persistence.db import transaction
from app.persistence.models import EMBEDDING_DIM, Runbook
from tests.integration.conftest import Login

NOW = datetime(2026, 1, 15, 12, tzinfo=UTC)
Embed = Callable[..., Any]


def unit(position: int) -> list[float]:
    return [1.0 if index == position else 0.0 for index in range(EMBEDDING_DIM)]


@pytest.fixture
async def semantic(quick: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Only RB-DE-022 has a vector, and every question points exactly at it."""
    monkeypatch.setattr(get_settings(), "semantic_search_enabled", True)
    monkeypatch.setattr(get_settings(), "ollama_url", "http://ollama.test")
    async with transaction() as session:
        await session.execute(update(Runbook).where(Runbook.code == "RB-DE-022").values(embedding=unit(0)))
    asked: list[str] = []

    async def fake(texts: list[str], transport: Any = None) -> list[list[float]]:
        asked.extend(texts)
        return [unit(0) for _ in texts]

    monkeypatch.setattr(embeddings, "embed", fake)
    yield asked
    async with transaction() as session:
        await session.execute(update(Runbook).values(embedding=None))


async def test_nothing_related_gives_no_runbook(quick: str) -> None:
    async with transaction() as session:
        assert await search_runbooks(session, "Wann öffnet die Kantine?", as_of=NOW) == []
        assert await search_runbooks(session, "und oder aber", as_of=NOW) == []


async def test_runbook_from_the_future_is_not_shown(quick: str) -> None:
    async with transaction() as session:
        early = datetime(2025, 11, 20, tzinfo=UTC)
        hits = await search_runbooks(session, "Schichtübergabe", as_of=early)
        assert "RB-DE-027" not in {hit.id for hit in hits}
        assert (await search_runbooks(session, "Schichtübergabe", as_of=NOW))[0].id == "RB-DE-027"


async def test_meaning_finds_what_words_do_not(semantic: list[str]) -> None:
    async with transaction() as session:
        assert await search_runbooks(session, "xyz", as_of=NOW) == []
        hits = await search_runbooks(session, "xyz", as_of=NOW, vector=unit(0))
        assert [hit.id for hit in hits] == ["RB-DE-022"]
        assert await search_runbooks(session, "xyz", as_of=NOW, vector=unit(1)) == [], "too far away"


async def test_search_api_hides_identifiers_from_the_model(
    login: Login, quick: str, semantic: list[str]
) -> None:
    client = await login("support", quick)
    body = await client.ok("/runbooks/search", q="Was ist mit PROC-2026-00482 und 51238696781?")
    assert body["mode"] == "hybrid"
    assert "00482" not in semantic[0]
    assert "51238696781" not in semantic[0]


async def test_search_survives_a_missing_model(
    login: Login, quick: str, semantic: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(texts: list[str], transport: Any = None) -> list[list[float]]:
        raise ProviderError("PROVIDER_UNAVAILABLE")

    monkeypatch.setattr(embeddings, "embed", broken)
    body = await (await login("support", quick)).ok("/runbooks/search", q="Zertifikat abgelaufen")
    assert body["mode"] == "fulltext"
    assert body["hits"][0]["id"] == "RB-DE-022"


@pytest.mark.parametrize("vectors", [None, [], [[0.1, 0.2]], ["x"]])
async def test_wrong_vectors_are_refused(vectors: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "ollama_url", "http://ollama.test")
    double = httpx.MockTransport(lambda _: httpx.Response(200, json={"embeddings": vectors}))
    with pytest.raises(ProviderError, match="INVALID_OUTPUT"):
        await embeddings.embed(["Frage"], double)


async def test_index_command(quick: str, semantic: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert await cli.knowledge_embed(cli.parser().parse_args(["knowledge", "embed"])) == 0
    assert "embedded 49 runbooks" in capsys.readouterr().out
    async with transaction() as session:
        assert await session.scalar(select(Runbook.id).where(Runbook.embedding.is_(None))) is None


async def test_semantic_commands_need_the_switch() -> None:
    with pytest.raises(RuntimeError, match="SEMANTIC_SEARCH_ENABLED"):
        await cli.knowledge_embed(cli.parser().parse_args(["knowledge", "embed"]))


async def test_evaluation_of_the_full_text_search(quick: str) -> None:
    """Guards against a silent loss of quality. The measured values are documented in docs/ai.md."""
    async with transaction() as session:
        metrics, failures = await evaluate(session, as_of=NOW, split="test", semantic=False)
    assert metrics.questions_with_answer + metrics.questions_without_answer == 30
    assert metrics.hit_at_3 >= 0.55
    assert metrics.correct_refusals >= 0.5
    assert metrics.valid_links == 1.0
    assert len(failures) == round(22 * (1 - metrics.hit_at_3)) + round(8 * (1 - metrics.correct_refusals))


def test_expected_answers_exist() -> None:
    questions = json.loads((ROOT / "fixtures/eval/runbook_questions.json").read_text(encoding="utf-8"))
    codes = {path.stem for path in (ROOT / "runbooks/de").glob("*.md")}
    assert all(set(q["expected"]) <= codes for q in questions)
    assert len({q["question"] for q in questions}) == len(questions) == 42
