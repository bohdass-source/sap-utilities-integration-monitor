"""The facts of an explanation follow the current findings, also after a late or corrected message."""

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.adapters.base import FetchError, Page, RawItem
from app.adapters.cloud_integration import CloudIntegrationLogReader
from app.ai import explain as explain_module
from app.ai.facts import CaseFacts, collect_facts
from app.ai.providers import OllamaProvider, OpenAIProvider
from app.ai.retrieval import search_runbooks
from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.persistence.db import transaction
from app.persistence.models import Incident, Runbook
from app.services import collector
from tests.integration.conftest import Client, Feed, Login, drain
from tests.integration.test_explanations import DRAFT, ask, main_incident, model, ollama
from tests.integration.test_observation_limits import empty_queue, pages, reply
from tests.integration.test_reliability import client, push, request

__all__ = ["client", "empty_queue", "model", "pages"]
NOW = datetime(2026, 1, 15, 12, tzinfo=UTC)


async def cases(feed: Feed) -> dict[str, tuple[Incident, CaseFacts]]:
    async with transaction() as session:
        rows = await session.scalars(select(Incident).where(Incident.workspace_id == feed.workspace_id))
        return {row.rule_code: (row, await collect_facts(session, row)) for row in rows}


async def deliver(client: httpx.AsyncClient, feed: Feed, *events: dict[str, Any]) -> None:
    for event in events:
        assert (await push(client, feed, event)).status_code == 202
        await drain()
        await drain()


async def test_reply_in_time_that_was_reported_late_is_not_called_missing(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    await deliver(client, feed, request(feed, at="09:00"))
    assert "Fachliche Antwort des Partners" in (await cases(feed))["REPLY_MISSING_IDENT"][1].missing
    await deliver(client, feed, reply(feed, at="09:05"))
    incident, case = (await cases(feed))["REPLY_MISSING_IDENT"]
    assert incident.recovered_at
    assert "fristgerecht" in case.facts[0]
    assert not case.missing
    assert case.hypothesis is None
    assert "Wir warten" not in case.waiting_text


async def test_late_reply_keeps_the_breach_and_names_the_arrival(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    await deliver(client, feed, request(feed, at="09:00"), reply(feed, at="09:30"))
    _, case = (await cases(feed))["REPLY_MISSING_IDENT"]
    assert "erst nach Ablauf" in case.facts[0]
    assert not case.missing


async def test_nobody_waits_for_the_reply_to_a_failed_request(client: httpx.AsyncClient, feed: Feed) -> None:
    failed = request(feed, "EV-2", "09:02") | {"technical_status": "FAILED", "http_status": 503}
    await deliver(client, feed, request(feed, at="09:00"), failed)
    found = await cases(feed)
    assert found
    for _, case in found.values():
        assert "Wir warten" not in case.waiting_text


async def test_recovered_source_is_described_in_the_past(feed: Feed, pages: Any) -> None:
    def page(*events: dict[str, Any]) -> Page:
        return Page([RawItem(number, event) for number, event in enumerate(events, start=1)])

    pages(page(request(feed)))
    await collector.collect(feed.source_id)
    await drain()

    class Broken:
        async def fetch_page(self, cursor: str | None, high_water: int) -> Page:
            raise FetchError("UNEXPECTED_STATUS", 500)

    @asynccontextmanager
    async def broken(*_: Any) -> Any:
        yield Broken()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(collector, "build_adapter", broken)
        await collector.collect(feed.source_id)
        await drain()
    pages(page(request(feed), reply(feed, at="11:58")))
    await collector.collect(feed.source_id)
    await drain()
    [(incident, case)] = (await cases(feed)).values()
    assert incident.recovered_at
    assert not any("derzeit nicht beobachtbar" in fact for fact in case.facts)
    assert not case.missing


@pytest.mark.parametrize(
    ("code", "part"),
    [
        (None, "keinen Fehlercode gemeldet"),
        ("MISSING_MALO_ID", "erklärt den Fehler in diesem Schritt nicht"),
        ("ZZZ_NEW", "im Katalog nicht beschrieben"),
    ],
)
async def test_unexplained_failure_says_what_is_known_about_the_code(
    client: httpx.AsyncClient, feed: Feed, code: str | None, part: str
) -> None:
    await deliver(client, feed, request(feed) | {"technical_status": "FAILED", "error_code": code})
    _, case = (await cases(feed))["UNKNOWN_CAUSE"]
    assert any(part in fact for fact in case.facts), case.facts
    assert case.hypothesis is None


async def test_model_adds_no_cause_that_the_rules_do_not_know(
    quick: str, login: Login, model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = await login("support")
    real = collect_facts

    async def without_hypothesis(*arguments: Any) -> CaseFacts:
        case = await real(*arguments)
        case.hypothesis = None
        return case

    monkeypatch.setattr(explain_module, "collect_facts", without_hypothesis)
    model(ollama(DRAFT | {"hypothesis_de": "Das Zertifikat könnte abgelaufen sein."}))
    result = await ask(client, await main_incident(client), model=True)
    assert result["fallback_reason"] is None
    assert result["explanation"]["hypothesis_de"] is None
    assert "Zertifikat" not in result["answer_de"]


@pytest.mark.parametrize(
    "body",
    [
        {"message": "text"},
        [],
        {"message": {"content": json.dumps(DRAFT | {"hypothesis_de": "abc\0def"})}},
    ],
)
async def test_unusable_model_answers_fall_back(quick: str, login: Login, model: Any, body: Any) -> None:
    model(lambda _: httpx.Response(200, json=body))
    client = await login("support")
    result = await ask(client, await main_incident(client), model=True)
    assert result["fallback_reason"] in ("INVALID_OUTPUT", "PROVIDER_UNAVAILABLE")
    assert result["explanation"]["mode"] == "rules"


async def test_unusable_token_count_does_not_discard_the_answer(quick: str, login: Login, model: Any) -> None:
    body = {"message": {"content": json.dumps(DRAFT)}, "eval_count": "many", "prompt_eval_count": -1}
    model(lambda _: httpx.Response(200, json=body))
    client = await login("support")
    result = await ask(client, await main_incident(client), model=True)
    assert result["fallback_reason"] is None
    assert (result["tokens_in"], result["tokens_out"]) == (None, None)


async def test_waiting_for_a_model_does_not_block_other_users(
    quick: str, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = asyncio.Event()

    async def slow(_: httpx.Request) -> httpx.Response:
        await release.wait()
        return httpx.Response(200, json={"message": {"content": json.dumps(DRAFT)}})

    settings = get_settings().model_copy(update={"ollama_model": "x", "ollama_url": "http://model.test"})
    monkeypatch.setattr(
        explain_module, "build_provider", lambda: OllamaProvider(settings, httpx.MockTransport(slow))
    )
    client, other = await login("support"), await login("beratung")
    key = await main_incident(client)
    asked = [asyncio.create_task(ask(client, key, model=True)) for _ in range(16)]
    try:
        async with asyncio.timeout(10):
            answered = asyncio.as_completed(asked)
            for _ in range(13):
                await next(answered)
            assert (await other.get("/overview")).status_code == 200
    finally:
        release.set()
    reasons = [result["fallback_reason"] for result in await asyncio.gather(*asked)]
    assert reasons.count("MODEL_BUSY") == 13
    assert reasons.count(None) == 3


async def test_external_model_never_sees_the_typed_question(
    quick: str, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.content.decode())
        return httpx.Response(503)

    settings = Settings(
        ai_provider="openai", ai_external_enabled=True, openai_api_key="test-key", openai_model="test"
    )
    monkeypatch.setattr(
        explain_module, "build_provider", lambda: OpenAIProvider(settings, httpx.MockTransport(answer))
    )
    client = await login("support")
    await ask(client, await main_incident(client), "Warum hat Erika Muster das blockiert?", model=True)
    assert seen
    assert "Muster" not in seen[0]
    assert "wahrscheinliche Ursache" in json.dumps(json.loads(seen[0]), ensure_ascii=False)


@pytest.mark.parametrize("query", ["Stammdatenänderung", "Lieferung zurückgewiesen", "Änderung"])
async def test_search_words_are_stemmed_once(quick: str, query: str) -> None:
    async with transaction() as session:
        assert await search_runbooks(session, query, as_of=NOW)


async def test_incident_never_shows_a_runbook_of_the_future(quick: str, login: Login) -> None:
    client: Client = await login("support")
    async with transaction() as session:
        current = await session.scalar(select(Runbook).where(Runbook.code == "RB-DE-001"))
        assert current
        skipped = ("id", "search", "embedding")
        values = {c.key: getattr(current, c.key) for c in Runbook.__table__.columns if c.key not in skipped}
        planned = Runbook(
            id=uuid.uuid4(),
            **(values | {"version": 2, "title": "Zukunft", "valid_from": datetime(2027, 1, 1, tzinfo=UTC)}),
        )
        session.add(planned)
    try:
        detail = await client.ok(f"/incidents/{await main_incident(client)}")
        assert detail["runbook"]["version"] == (await client.ok("/runbooks/RB-DE-001"))["version"] == 1
    finally:
        async with transaction() as session:
            await session.delete(await session.get_one(Runbook, planned.id))


@pytest.mark.parametrize(
    ("base", "link"),
    [
        ("https://t.example.test/api/v1/", "https://t.example.test:443/api/v1/"),
        ("https://T.Example.test/api/v1/", "https://t.example.test/api/v1/"),
    ],
)
async def test_same_address_in_another_notation_is_followed(base: str, link: str) -> None:
    body = {"d": {"results": [], "__next": link + "MessageProcessingLogs?$skiptoken=2"}}
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    async with httpx.AsyncClient(base_url=base, transport=transport) as http:
        assert (await CloudIntegrationLogReader(http, "cpi-01", []).fetch_page(None, 0)).next_cursor


@pytest.mark.parametrize("host", ["user@t.example.test", "t.example.test:8443", "t.example.test:99999"])
async def test_other_address_is_never_followed(host: str) -> None:
    body = {"d": {"results": [], "__next": f"https://{host}/api/v1/MessageProcessingLogs?$skiptoken=2"}}
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    async with httpx.AsyncClient(base_url="https://t.example.test/api/v1/", transport=transport) as http:
        with pytest.raises(FetchError, match="UNTRUSTED_NEXT_LINK"):
            await CloudIntegrationLogReader(http, "cpi-01", []).fetch_page(None, 0)


def test_server_errors_use_the_same_log_format() -> None:
    root = logging.getLogger()
    before = root.handlers[:], root.level
    server = logging.getLogger("uvicorn.error")
    server.addHandler(logging.StreamHandler())
    try:
        setup_logging("INFO")
        assert not server.handlers
        assert server.propagate
    finally:
        root.handlers[:], root.level = before


async def test_answered_repetition_does_not_hide_the_proven_violation(
    client: httpx.AsyncClient, feed: Feed
) -> None:
    failed = request(feed, "E2", "11:31") | {"technical_status": "FAILED", "http_status": 503}
    await deliver(client, feed, request(feed, "E1", "11:00"), failed, request(feed, "E3", "11:32"))
    in_time = reply(feed, "R", "11:40")
    await deliver(client, feed, in_time)
    incident, case = (await cases(feed))["REPLY_MISSING_IDENT"]
    assert {"deadline:E1", "deadline:E3"} <= set(incident.occurrence_ids)
    text = " ".join(case.facts)
    assert "fristgerecht" not in text
    assert "15.01.2026, 12:15 Uhr abgelaufen" in text
