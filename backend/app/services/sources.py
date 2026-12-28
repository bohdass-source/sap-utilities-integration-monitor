"""Administration of event sources that are not part of a demo profile."""

import uuid
from collections.abc import Collection
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.jsonl import LineError, read_lines, resolve_import_file
from app.adapters.registry import readable_adapters
from app.core.clock import system_now, workspace_now
from app.core.config import get_settings
from app.core.security import hash_token, new_token
from app.domain.enums import CollectionState
from app.domain.errors import Conflict
from app.domain.events import redact_text
from app.persistence.db import transaction
from app.persistence.models import Source, Workspace
from app.services import audit, jobs, rejected
from app.services.ingestion import Delivery, IngestResult, ingest
from app.services.processing import lock_workspace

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
        if adapter == "cloud_integration" and workspace.profile:
            # Everything in a demo workspace is labelled as simulation, which would be false for real logs.
            raise RuntimeError("real logs need a workspace of their own; create one with 'admin create'")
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


async def resume(workspace_key: str, source_key: str) -> None:
    """Read a paused source again, after the cause was fixed."""
    async with transaction() as session:
        workspace = await find_workspace(session, workspace_key)
        source = await _find(session, workspace, source_key)
        await request_reading(session, workspace, source, CLI)


async def request_reading(
    session: AsyncSession, workspace: Workspace, source: Source, actor: audit.Actor
) -> None:
    if source.adapter not in readable_adapters():
        raise Conflict("NOT_READABLE", "Diese Quelle kann nicht aktiv gelesen werden.")
    source.collection_state = CollectionState.ACTIVE
    await jobs.enqueue_collect(session, source)
    audit.record(
        session,
        workspace.id,
        actor,
        "source.reread_requested",
        "source",
        source.source_key,
        workspace_now(workspace),
    )


async def acknowledge_rejected(workspace_key: str, source_key: str) -> int:
    async with transaction() as session:
        workspace = await find_workspace(session, workspace_key)
        source = await _find(session, workspace, source_key)
        references = await rejected.open_references(session, source.id)
        return await accept_rejected(
            session, workspace, source, references, CLI, "Über die Kommandozeile bestätigt."
        )


async def accept_rejected(
    session: AsyncSession,
    workspace: Workspace,
    source: Source,
    references: Collection[str],
    actor: audit.Actor,
    reason: str,
) -> int:
    """Unreadable entries were checked by a person. Deadlines behind them can be judged again."""
    await lock_workspace(session, workspace.id)
    number = await rejected.settle(session, source.id, references, actor.id)
    if number:
        audit.record(
            session,
            workspace.id,
            actor,
            "source.rejected_acknowledged",
            "source",
            source.source_key,
            workspace_now(workspace),
            entries=number,
            reason=redact_text(reason),
        )
        await jobs.enqueue(session, workspace.id, jobs.EVALUATE, {}, dedupe_key="evaluate")
    return number


async def import_file(
    workspace_key: str, source_key: str, name: str
) -> tuple[dict[IngestResult, int], list[LineError]]:
    """Each batch is committed on its own. Running the same file again only finds duplicates.

    A file proves nothing about the time after its newest event, and nothing at all before it is complete.
    """
    path = resolve_import_file(name)
    totals = dict.fromkeys(IngestResult, 0)
    errors: list[LineError] = []
    batch: list[Delivery] = []
    newest: datetime | None = None

    async def flush(*, complete: bool = False) -> None:
        async with transaction() as session:
            # The same order as in the worker, which would otherwise wait for this transaction and vice versa.
            workspace = await lock_workspace(session, (await find_workspace(session, workspace_key)).id)
            source = await _find(session, workspace, source_key, "jsonl")
            for result in await ingest(session, workspace, source, batch):
                totals[result] += 1
            source.last_attempt_at = workspace_now(workspace)
            if complete:
                await _record_line_errors(session, source, path.name, errors)
                if source.last_success_at is None:
                    await rejected.date_first_reading(session, source.id)
                if newest:
                    source.last_success_at = max(source.last_success_at or newest, newest)
                await jobs.enqueue(session, workspace.id, jobs.EVALUATE, {}, dedupe_key="evaluate")
            _touch(workspace)
        batch.clear()

    for _, item in read_lines(path, source_key):
        if isinstance(item, LineError):
            errors.append(item)
            continue
        batch.append(Delivery(item))
        newest = max(newest or item.occurred_at, item.occurred_at)
        if len(batch) >= IMPORT_BATCH:
            await flush()
    await flush(complete=True)
    return totals, errors


async def _record_line_errors(
    session: AsyncSession, source: Source, file: str, errors: list[LineError]
) -> None:
    # The digest tells an entry that somebody has checked from the one in tomorrow's export of that name.
    refused = [
        rejected.Rejected(f"{file}:{e.line}:{e.digest}", f"{e.code} {e.detail}".strip(), e.reported_at)
        for e in errors
    ]
    # A corrected copy of the same file settles the lines that can be read now. Lines may have moved in it, so
    # an entry without a time stands for everything that the open entries of the file have stood for.
    known = {r for r in await rejected.open_references(session, source.id) if r.startswith(f"{file}:")}
    since = await rejected.oldest_time(session, source.id, known)
    lines = {f"{file}:{e.line}" for e in errors}
    settled = {r for r in known if r.rpartition(":")[0] not in lines}
    await rejected.settle(session, source.id, settled)
    for start in range(0, len(refused), IMPORT_BATCH):
        await rejected.record(session, source, refused[start : start + IMPORT_BATCH], since=since)


async def _find(
    session: AsyncSession, workspace: Workspace, source_key: str, adapter: str | None = None
) -> Source:
    source = await session.scalar(
        select(Source).where(Source.workspace_id == workspace.id, Source.source_key == source_key)
    )
    if source is None or (adapter and source.adapter != adapter):
        kind = f"{adapter} source" if adapter else "source"
        raise RuntimeError(f"no {kind} '{source_key}' in workspace '{workspace.key}'")
    return source


def _touch(workspace: Workspace) -> None:
    """Additional data means that 'demo verify' can no longer compare with the initial state."""
    if workspace.profile:
        workspace.user_modified_at = workspace.user_modified_at or system_now()
