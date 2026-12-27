"""Administration of event sources that are not part of a demo profile."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.jsonl import LineError, read_lines, resolve_import_file
from app.core.clock import system_now, workspace_now
from app.core.config import get_settings
from app.core.security import hash_token, new_token
from app.domain.enums import CollectionState
from app.persistence.db import transaction
from app.persistence.models import Source, Workspace
from app.services import audit
from app.services.ingestion import Delivery, IngestResult, ingest

CLI = audit.Actor("CLI", "SYSTEM")
IMPORT_BATCH = 500


async def find_workspace(session: AsyncSession, key: str) -> Workspace:
    workspace = await session.scalar(select(Workspace).where(Workspace.key == key))
    if workspace is None:
        raise RuntimeError(f"workspace '{key}' does not exist")
    return workspace


async def create_source(
    workspace_key: str, source_key: str, name: str, kind: str, adapter: str
) -> str | None:
    """Returns the service token of a push source once; only its hash is stored."""
    if adapter == "cloud_integration" and not get_settings().cpi_live_enabled:
        raise RuntimeError("set CPI_LIVE_ENABLED, CPI_BASE_URL and CPI_BEARER_TOKEN first")
    async with transaction() as session:
        workspace = await find_workspace(session, workspace_key)
        exists = select(Source.id).where(Source.workspace_id == workspace.id, Source.source_key == source_key)
        if await session.scalar(exists):
            raise RuntimeError(f"source '{source_key}' already exists")
        token = new_token() if adapter == "push" else None
        session.add(
            Source(
                id=uuid.uuid4(),
                workspace_id=workspace.id,
                source_key=source_key,
                name=name,
                system_kind=kind,
                adapter=adapter,
                token_hash=hash_token(token) if token else None,
                collection_state=CollectionState.ACTIVE,
            )
        )
        _touch(workspace)
        audit.record(
            session, workspace.id, CLI, "source.created", "source", source_key, workspace_now(workspace)
        )
        return token


async def rotate_token(workspace_key: str, source_key: str) -> str:
    async with transaction() as session:
        workspace = await find_workspace(session, workspace_key)
        source = await _find(session, workspace, source_key, "push")
        token = new_token()
        source.token_hash = hash_token(token)
        audit.record(
            session, workspace.id, CLI, "source.token_rotated", "source", source_key, workspace_now(workspace)
        )
        return token


async def import_file(
    workspace_key: str, source_key: str, name: str
) -> tuple[dict[IngestResult, int], list[LineError]]:
    """Each batch is committed on its own. Running the same file again only finds duplicates."""
    path = resolve_import_file(name)
    totals = dict.fromkeys(IngestResult, 0)
    errors: list[LineError] = []
    batch: list[Delivery] = []

    async def flush() -> None:
        async with transaction() as session:
            workspace = await find_workspace(session, workspace_key)
            source = await _find(session, workspace, source_key, "jsonl")
            for result in await ingest(session, workspace, source, batch):
                totals[result] += 1
            source.last_attempt_at = source.last_success_at = workspace_now(workspace)
            _touch(workspace)
        batch.clear()

    for _, item in read_lines(path, source_key):
        if isinstance(item, LineError):
            errors.append(item)
            continue
        batch.append(Delivery(item))
        if len(batch) >= IMPORT_BATCH:
            await flush()
    await flush()
    return totals, errors


async def _find(session: AsyncSession, workspace: Workspace, source_key: str, adapter: str) -> Source:
    source = await session.scalar(
        select(Source).where(Source.workspace_id == workspace.id, Source.source_key == source_key)
    )
    if source is None or source.adapter != adapter:
        raise RuntimeError(f"no {adapter} source '{source_key}' in workspace '{workspace.key}'")
    return source


def _touch(workspace: Workspace) -> None:
    """Additional data means that 'demo verify' can no longer compare with the initial state."""
    if workspace.profile:
        workspace.user_modified_at = workspace.user_modified_at or system_now()
