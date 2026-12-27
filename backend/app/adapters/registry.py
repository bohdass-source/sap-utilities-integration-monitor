from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import select

from app.adapters.base import FetchError, SourceAdapter
from app.adapters.cloud_integration import UNFINISHED, CloudIntegrationLogReader, cloud_integration_client
from app.adapters.demo import DemoAdapter, simulator_client
from app.core.config import get_settings
from app.persistence.db import transaction
from app.persistence.models import Message, Source, Workspace

MAX_FOLLOW_UPS = 50


@asynccontextmanager
async def build_adapter(workspace: Workspace, source: Source) -> AsyncIterator[SourceAdapter]:
    """Endpoints come from the configuration only; no user input reaches a URL."""
    if source.adapter == "demo" and get_settings().demo_mode:
        async with simulator_client() as client:
            yield DemoAdapter(client, workspace, source)
        return
    if source.adapter == "cloud_integration" and get_settings().cpi_live_enabled:
        async with transaction() as session:
            unfinished = await session.scalars(
                select(Message.message_id)
                .where(Message.source_id == source.id, Message.technical_status.in_(UNFINISHED))
                .order_by(Message.first_observed_at.desc())
                .limit(MAX_FOLLOW_UPS)
            )
        async with cloud_integration_client() as client:
            yield CloudIntegrationLogReader(client, source.source_key, list(unfinished))
        return
    raise FetchError("ADAPTER_NOT_CONFIGURED")
