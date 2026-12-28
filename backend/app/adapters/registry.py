from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from sqlalchemy import func, select, update

from app.adapters.base import FetchError, SourceAdapter
from app.adapters.cloud_integration import UNFINISHED, CloudIntegrationLogReader, cloud_integration_client
from app.adapters.demo import DemoAdapter, simulator_client
from app.core.clock import workspace_now
from app.core.config import get_settings
from app.persistence.db import transaction
from app.persistence.models import Message, Source, Workspace

MAX_FOLLOW_UPS = 50
# After this time the service has deleted its log, so asking again cannot bring news.
FOLLOW_UP_WINDOW = timedelta(days=30)


def readable_adapters() -> set[str]:
    """Adapters that can be read with the present configuration. Push and file sources are never read."""
    settings = get_settings()
    configured = {"demo": settings.demo_mode, "cloud_integration": settings.cpi_live_enabled}
    return {name for name, enabled in configured.items() if enabled}


async def _unfinished(workspace: Workspace, source: Source) -> list[str]:
    """Messages whose status may still change, those that waited longest for a new look first."""
    async with transaction() as session:
        chosen = (
            select(Message.id)
            .where(
                Message.source_id == source.id,
                Message.technical_status.in_(UNFINISHED),
                Message.first_observed_at > workspace_now(workspace) - FOLLOW_UP_WINDOW,
            )
            .order_by(Message.last_follow_up_at.nulls_first(), Message.first_observed_at.desc())
            .limit(MAX_FOLLOW_UPS)
        )
        return list(
            await session.scalars(
                update(Message)
                .where(Message.id.in_(chosen.scalar_subquery()))
                .values(last_follow_up_at=func.now())
                .returning(Message.message_id)
            )
        )


@asynccontextmanager
async def build_adapter(workspace: Workspace, source: Source) -> AsyncIterator[SourceAdapter]:
    """Endpoints come from the configuration only; no user input reaches a URL."""
    if source.adapter not in readable_adapters():
        raise FetchError("ADAPTER_NOT_CONFIGURED")
    if source.adapter == "demo":
        async with simulator_client() as client:
            yield DemoAdapter(client, workspace, source)
        return
    unfinished = await _unfinished(workspace, source)
    async with cloud_integration_client() as client:
        yield CloudIntegrationLogReader(client, source.source_key, unfinished)
