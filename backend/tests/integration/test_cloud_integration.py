"""Contract of the SAP Cloud Integration log reader against a local double. No tenant is ever contacted."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.adapters import registry
from app.adapters.base import FetchError
from app.adapters.cloud_integration import FOLLOW_UP, CloudIntegrationLogReader
from app.adapters.registry import build_adapter
from app.core.config import ROOT, Settings, get_settings
from app.domain.events import EventIn
from app.persistence.db import transaction
from app.persistence.models import Checkpoint, InboxEvent, Message, Source, Workspace
from app.services import collector, sources
from app.workers import scheduler
from tests.integration.conftest import Feed, drain

BASE = "https://tenant.example.test/api/v1/"
FIXTURES = ROOT / "fixtures" / "contracts" / "cloud_integration"
Handler = Callable[[httpx.Request], httpx.Response]


def fixture(name: str) -> dict[str, Any]:
    body: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return body


class Tenant:
    """Answers like the documented service and keeps every request for inspection."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.finished = False
        self.fail_second_page = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        query = request.url.params
        if query.get("$filter", "").startswith("MessageGuid eq"):
            return httpx.Response(200, json=fixture("message-later" if self.finished else "empty"))
        if "$skiptoken" in query:
            if self.fail_second_page:
                return httpx.Response(404)
            return httpx.Response(200, json=fixture("page-2"))
        return httpx.Response(200, json=fixture("page-1"))


def client_for(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE)


def reader(handler: Handler, unfinished: list[str] | None = None) -> CloudIntegrationLogReader:
    return CloudIntegrationLogReader(client_for(handler), "cpi-01", unfinished or [])


@pytest.fixture
async def live(feed: Feed, monkeypatch: pytest.MonkeyPatch) -> tuple[Feed, Tenant, Any]:
    tenant = Tenant()
    monkeypatch.setattr(get_settings(), "cpi_live_enabled", True)
    monkeypatch.setattr(registry, "cloud_integration_client", lambda: client_for(tenant))
    await sources.create_source(feed.key, "cpi-01", "CPI", "CPI", "cloud_integration")
    async with transaction() as session:
        source_id = await session.scalar(
            select(Source.id).where(Source.workspace_id == feed.workspace_id, Source.source_key == "cpi-01")
        )
    return feed, tenant, source_id


async def test_request_uses_only_documented_options() -> None:
    tenant = Tenant()
    page = await reader(tenant).fetch_page(None, 1768467840000)  # 2026-01-15T09:04:00Z
    query = tenant.requests[0].url.params
    assert tenant.requests[0].method == "GET"
    assert tenant.requests[0].url.path == "/api/v1/MessageProcessingLogs"
    # 15 minutes of overlap, UTC, and no zone suffix.
    assert query["$filter"] == "LogStart ge datetime'2026-01-15T08:49:00'"
    assert query["$orderby"] == "LogStart asc"
    assert page.next_cursor is not None
    assert "$skiptoken=2" in page.next_cursor


async def test_missing_facts_stay_empty() -> None:
    page = await reader(Tenant()).fetch_page(None, 0)
    event = EventIn.model_validate(page.items[0].payload)
    assert (event.message_id, event.technical_status) == ("AGlSIMULATION-0001", "COMPLETED")
    assert event.occurred_at.isoformat() == "2026-01-15T09:01:02.350000+00:00"
    for name in ("process_id", "business_outcome", "http_status", "malo_id_present", "error"):
        assert getattr(event, name) is None, name


async def test_unknown_status_keeps_its_original_code() -> None:
    page = await reader(Tenant()).fetch_page(f"{BASE}MessageProcessingLogs?$skiptoken=2", 0)
    event = EventIn.model_validate(page.items[1].payload)
    assert (event.technical_status, event.raw_status) == ("UNKNOWN", "SOMETHING_NEW")
    assert event.interface_id is None, "a name that is no valid key is not reshaped into one"


@pytest.mark.parametrize(
    "link",
    [
        "https://attacker.example.test/api/v1/MessageProcessingLogs?$skiptoken=2",
        "http://tenant.example.test/api/v1/MessageProcessingLogs?$skiptoken=2",
        "https://tenant.example.test:8443/api/v1/MessageProcessingLogs?$skiptoken=2",
        "https://tenant.example.test/api/v1/UserCredentials",
        "//attacker.example.test/api/v1/MessageProcessingLogs",
    ],
)
async def test_next_link_cannot_leave_the_resource(link: str) -> None:
    body = {"d": {"results": [], "__next": link}}
    with pytest.raises(FetchError, match="UNTRUSTED_NEXT_LINK"):
        await reader(lambda _: httpx.Response(200, json=body)).fetch_page(None, 0)


async def test_relative_next_link_is_accepted() -> None:
    body = {"d": {"results": [], "__next": "MessageProcessingLogs?$skiptoken=1000"}}
    page = await reader(lambda _: httpx.Response(200, json=body)).fetch_page(None, 0)
    assert page.next_cursor == f"{BASE}MessageProcessingLogs?$skiptoken=1000"


@pytest.mark.parametrize("body", [{}, {"d": {}}, {"d": {"results": [{"MessageGuid": "x"}]}}, {"d": None}, []])
async def test_unexpected_answer_is_an_error_and_not_an_empty_page(body: Any) -> None:
    with pytest.raises(FetchError, match="INVALID_PAGE"):
        await reader(lambda _: httpx.Response(200, json=body)).fetch_page(None, 0)


async def test_message_ids_are_not_built_into_a_filter_unchecked() -> None:
    adapter = reader(Tenant(), ["AGl-ok_1", "x' or Status eq 'FAILED"])
    assert adapter.unfinished == ["AGl-ok_1"]


async def test_collecting_twice_changes_nothing(live: tuple[Feed, Tenant, Any]) -> None:
    feed, _, source_id = live
    for _ in range(2):
        assert (await collector.collect(source_id)).error is None
        await drain()
    async with transaction() as session:
        events = list(
            await session.scalars(select(InboxEvent).where(InboxEvent.workspace_id == feed.workspace_id))
        )
        messages = list(await session.scalars(select(Message).where(Message.source_id == source_id)))
        checkpoint = await session.scalar(select(Checkpoint).where(Checkpoint.source_id == source_id))
    assert len(events) == 4, "two messages with the same start time are both kept"
    assert sum(e.redelivery_count for e in events) == 0
    assert {m.message_id[-4:]: m.technical_status for m in messages} == {
        "0001": "COMPLETED",
        "0002": "PROCESSING",
        "0003": "FAILED",
        "0004": "UNKNOWN",
    }
    assert checkpoint
    assert checkpoint.high_water == 1768467900000


async def test_unfinished_message_is_asked_for_until_it_is_final(live: tuple[Feed, Tenant, Any]) -> None:
    _, tenant, source_id = live
    await collector.collect(source_id)
    await drain()
    tenant.finished = True
    await collector.collect(source_id)
    await drain()
    asked = [r.url.params["$filter"] for r in tenant.requests if "Guid eq" in r.url.params.get("$filter", "")]
    assert asked == ["MessageGuid eq 'AGlSIMULATION-0002'"]
    async with transaction() as session:
        message = await session.scalar(
            select(Message).where(Message.source_id == source_id, Message.message_id == "AGlSIMULATION-0002")
        )
        assert message
        assert (message.technical_status, message.observation_count) == ("COMPLETED", 2)
    tenant.requests.clear()
    await collector.collect(source_id)
    assert not [r for r in tenant.requests if "Guid eq" in r.url.params.get("$filter", "")]


async def test_failure_between_pages_loses_nothing(live: tuple[Feed, Tenant, Any]) -> None:
    _, tenant, source_id = live
    tenant.fail_second_page = True
    assert (await collector.collect(source_id)).error == "UNEXPECTED_STATUS"
    tenant.fail_second_page = False
    assert (await collector.collect(source_id)).error is None
    await drain()
    async with transaction() as session:
        found = await session.scalars(select(Message.message_id).where(Message.source_id == source_id))
        assert len(list(found)) == 4


async def test_off_by_default(feed: Feed) -> None:
    assert get_settings().cpi_live_enabled is False
    with pytest.raises(RuntimeError, match="CPI_LIVE_ENABLED"):
        await sources.create_source(feed.key, "cpi-02", "CPI", "CPI", "cloud_integration")
    source = Source(source_key="cpi-02", adapter="cloud_integration")
    with pytest.raises(FetchError, match="ADAPTER_NOT_CONFIGURED"):
        async with build_adapter(Workspace(), source):
            pass
    await scheduler.tick()


async def test_check_reports_reachability() -> None:
    assert await reader(Tenant()).check()
    assert not await reader(lambda _: httpx.Response(401)).check()
    assert reader(Tenant(), ["a"]).capabilities().provides_business_outcome is False
    assert (await reader(Tenant(), ["a"]).fetch_page(FOLLOW_UP, 0)).next_cursor is None


@pytest.mark.parametrize(
    "values",
    [
        {"cpi_base_url": "http://tenant.example.test/api/v1", "cpi_bearer_token": "t"},
        {"cpi_base_url": "https://user:pw@tenant.example.test/api/v1", "cpi_bearer_token": "t"},
        {"cpi_base_url": "", "cpi_bearer_token": "t"},
        {"cpi_base_url": "https://tenant.example.test/api/v1", "cpi_bearer_token": ""},
    ],
)
def test_unsafe_live_configuration_is_refused(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Settings(cpi_live_enabled=True, **values)
