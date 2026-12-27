"""Real PostgreSQL, created from zero by the migrations. The simulator runs in this process, so the
tests never open a connection to any other host."""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.engine import make_url

import simulator.main as simulator
from alembic import command
from app.adapters import registry
from app.api import demo as demo_api
from app.core.config import get_settings
from app.main import create_app
from app.persistence.db import dispose_engine, transaction
from app.persistence.models import Incident, PolicyVersion, Process, Source, Workspace
from app.services import seeding, sources
from app.workers import worker
from simulator.model import SEED

BACKEND = Path(__file__).resolve().parents[2]
DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://suim:suim@127.0.0.1:55433/suim_test")
PASSWORD = "integration-tests-only"
SIMULATOR_TOKEN = "integration-simulator-token"


async def _recreate_database() -> None:
    url = make_url(DATABASE_URL)
    assert url.database, "TEST_DATABASE_URL needs a database name"
    assert url.database.endswith("_test"), "the test database is dropped, so its name must end with _test"
    admin = await asyncpg.connect(
        url.set(drivername="postgresql", database="postgres").render_as_string(False)
    )
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{url.database}"')
    finally:
        await admin.close()


@pytest.fixture(scope="session", autouse=True)
def database() -> None:
    os.environ.update(
        DATABASE_URL=DATABASE_URL,
        ENVIRONMENT="test",
        DEMO_MODE="true",
        DEMO_USER_PASSWORD=PASSWORD,
        SOURCE_TOKEN_PEPPER="integration-pepper",
        SIMULATOR_TOKEN=SIMULATOR_TOKEN,
        COLLECT_BACKOFF_BASE="0.001",
        LOGIN_RATE_PER_MINUTE="100000",
        EXPLAIN_RATE_PER_MINUTE="100000",
        AI_PROVIDER="rules",
    )
    get_settings.cache_clear()
    asyncio.run(_recreate_database())
    config = Config(BACKEND / "alembic.ini")
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(config, "head")


@pytest.fixture(scope="session", autouse=True)
async def engine(database: None) -> AsyncIterator[None]:
    yield
    await dispose_engine()


@pytest.fixture(scope="session", autouse=True)
def local_simulator(database: None) -> Iterator[None]:
    def client() -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(simulator.app),
            base_url="http://simulator",
            headers={"Authorization": f"Bearer {SIMULATOR_TOKEN}"},
        )

    patch = pytest.MonkeyPatch()
    patch.setattr(simulator, "TOKEN", SIMULATOR_TOKEN)
    for module in (registry, seeding, demo_api):
        patch.setattr(module, "simulator_client", client)
    yield
    patch.undo()


async def drain(_: uuid.UUID | None = None) -> None:
    await worker.run_until_idle()


Seed = Callable[[], Awaitable[str]]


@pytest.fixture
def seed_quick() -> Seed:
    """A private copy of the quick profile for tests that change something."""

    async def seed() -> str:
        key = f"q-{uuid.uuid4().hex[:10]}"
        await seeding.seed("quick", SEED, key, drain)
        return key

    return seed


@pytest.fixture(scope="session")
async def quick(local_simulator: None) -> str:
    """Shared and read only."""
    await seeding.seed("quick", SEED, "quick", drain)
    return "quick"


@pytest.fixture(scope="session")
async def isolated(local_simulator: None) -> str:
    await seeding.seed("isolated", SEED, "isolated", drain)
    return "isolated"


@pytest.fixture(scope="session")
async def app() -> Any:
    return create_app()


class Client(httpx.AsyncClient):
    """Adds the CSRF token and a fresh idempotency key to every command."""

    async def command(self, method: str, path: str, body: object = None, **headers: str) -> httpx.Response:
        send = {"Idempotency-Key": uuid.uuid4().hex, **headers}
        return await self.request(method, path, json=body, headers=send)

    async def ok(self, path: str, **params: Any) -> Any:
        response = await self.get(path, params=params)
        assert response.status_code == 200, f"{path}: {response.status_code} {response.text}"
        return response.json()


Login = Callable[..., Awaitable[Client]]


@pytest.fixture
async def login(app: Any) -> AsyncIterator[Login]:
    clients: list[Client] = []

    async def open_client(username: str | None, workspace: str = "quick", password: str = PASSWORD) -> Client:
        client = Client(transport=httpx.ASGITransport(app), base_url="http://test/api/v1")
        clients.append(client)
        if username:
            response = await client.post(
                "/auth/login", json={"username": username, "password": password, "workspace": workspace}
            )
            assert response.status_code == 200, response.text
            client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
        return client

    yield open_client
    for client in clients:
        await client.aclose()


@dataclass
class Feed:
    """An empty workspace on the demo clock with one push source."""

    key: str
    workspace_id: uuid.UUID
    source_id: uuid.UUID
    token: str
    source_key: str = "push-01"

    def event(self, event_id: str, step: str, at: str, **fields: Any) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "source_id": self.source_key,
            "event_id": event_id,
            "step": step,
            "occurred_at": f"2026-01-15T{at}:00Z",
            "technical_status": "COMPLETED",
            **fields,
        }


async def new_feed(now: datetime | None = None) -> Feed:
    key = f"w-{uuid.uuid4().hex[:10]}"
    workspace = Workspace(
        id=uuid.uuid4(),
        key=key,
        name=key,
        clock_mode="demo",
        demo_now=now or datetime(2026, 1, 15, 12, tzinfo=UTC),
        demo_releases=[],
    )
    async with transaction() as session:
        session.add(workspace)
        await session.flush()
        session.add(
            PolicyVersion(
                workspace_id=workspace.id,
                version=1,
                warn_after_seconds=600,
                breach_after_seconds=900,
                escalate_after_seconds=3600,
                valid_from=datetime(2020, 1, 1, tzinfo=UTC),
                note="Testregel",
            )
        )
    token = await sources.create_source(key, "push-01", "Push", "TEST", "push")
    assert token
    async with transaction() as session:
        source_id = await session.scalar(select(Source.id).where(Source.workspace_id == workspace.id))
    assert source_id
    return Feed(key, workspace.id, source_id, token)


@pytest.fixture
async def feed() -> Feed:
    return await new_feed()


async def incidents_of(workspace_id: uuid.UUID) -> list[Incident]:
    async with transaction() as session:
        rows = await session.scalars(
            select(Incident).where(Incident.workspace_id == workspace_id).order_by(Incident.incident_key)
        )
        return list(rows)


async def process_of(workspace_id: uuid.UUID, key: str) -> Process:
    async with transaction() as session:
        process = await session.scalar(
            select(Process).where(Process.workspace_id == workspace_id, Process.process_key == key)
        )
    assert process
    return process
