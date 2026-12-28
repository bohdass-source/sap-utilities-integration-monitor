"""Server-sent events: only the kind of change and an opaque id, limited to what the user may see."""

import asyncio
import json
import uuid
from collections import deque
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, resolve
from app.core.config import get_settings
from app.domain.errors import Unauthorized
from app.persistence.db import transaction
from app.persistence.models import Incident, Message, Process, StreamEvent
from app.services import queries
from app.services.queries import Filters, Scope

router = APIRouter(tags=["Aktualisierung"])
POLL_SECONDS = 1.0
REAUTHORIZE_EVERY = 10
LOOKBACK = 200


@router.get(
    "/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Hinweise auf Änderungen"}},
)
async def stream(request: Request) -> StreamingResponse:
    """Uses short transactions of its own, so an open stream never occupies a database connection."""
    token = request.cookies.get(get_settings().cookie_name, "")
    async with transaction() as session:
        principal = await resolve(session, token)
        if principal is None:
            raise Unauthorized()
        start = await session.scalar(select(func.coalesce(func.max(StreamEvent.id), 0)))
    return StreamingResponse(
        _events(request, token, principal, start or 0),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


async def _events(request: Request, token: str, principal: Principal, start: int) -> AsyncIterator[str]:
    yield "retry: 3000\nevent: ready\ndata: {}\n\n"
    position, round_no = start, 0
    # Identity values can become visible out of order, therefore a short lookback with known ids.
    seen: deque[int] = deque(maxlen=LOOKBACK * 5)
    while not await request.is_disconnected():
        await asyncio.sleep(POLL_SECONDS)
        round_no += 1
        async with transaction() as session:
            if round_no % REAUTHORIZE_EVERY == 0:
                current = await resolve(session, token)
                if current is None or (current.role, current.team) != (principal.role, principal.team):
                    yield "event: unauthorized\ndata: {}\n\n"
                    return
            rows = list(
                await session.execute(
                    select(StreamEvent.id, StreamEvent.kind, StreamEvent.object_id)
                    .where(
                        StreamEvent.workspace_id == principal.workspace_id,
                        StreamEvent.id > max(start, position - LOOKBACK),
                    )
                    .order_by(StreamEvent.id)
                    .limit(1000)
                )
            )
            known = set(seen)
            fresh = [row for row in rows if row.id not in known]
            changes = {(row.kind, row.object_id) for row in fresh}
            visible = await _visible(session, Scope.of(principal), changes)
        for row in fresh:
            seen.append(row.id)
            position = max(position, row.id)
        for kind, object_id in sorted(visible, key=str):
            yield f"event: change\ndata: {json.dumps({'kind': kind, 'id': str(object_id)})}\n\n"
        if not visible and round_no % 15 == 0:
            yield ": keep-alive\n\n"


async def _visible(
    session: AsyncSession, scope: Scope, changes: set[tuple[str, uuid.UUID]]
) -> set[tuple[str, uuid.UUID]]:
    if scope.team is None or not changes:
        return changes
    result: set[tuple[str, uuid.UUID]] = set()
    lookups: dict[str, tuple[Any, Any]] = {
        "incident": (queries.incidents, Incident.id),
        "notification": (queries.incidents, Incident.id),
        "process": (queries.processes, Process.id),
        "message": (queries.messages, Message.id),
    }
    for kind, (query, column) in lookups.items():
        ids = [object_id for k, object_id in changes if k == kind]
        if ids:
            allowed = await session.scalars(query(Filters(), scope, column).where(column.in_(ids)))
            result |= {(kind, object_id) for object_id in allowed}
    return result
