"""Idempotent execution of commands with side effects."""

import json
import uuid
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from time import monotonic
from typing import Annotated, Any

from fastapi import Header
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.core.clock import system_now
from app.core.security import hash_token
from app.domain.errors import Conflict, TooManyRequests
from app.persistence.models import IdempotencyKey, Workspace

IdempotencyHeader = Annotated[
    str, Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[A-Za-z0-9._:-]+$")
]


async def run_once(
    session: AsyncSession,
    principal: Principal,
    key: str,
    operation: str,
    body: BaseModel | None,
    action: Callable[[], Awaitable[dict[str, Any]]],
    *,
    changes_demo_state: bool = True,
) -> dict[str, Any]:
    """The key row and the effect share one transaction. A parallel twin waits on the unique index."""
    content = body.model_dump(mode="json") if body else None
    # Keyed, because the content may include a password and a plain hash would allow fast guessing.
    fingerprint = hash_token(json.dumps([operation, content], sort_keys=True))
    created = await session.scalar(
        insert(IdempotencyKey)
        .values(
            id=uuid.uuid4(),
            workspace_id=principal.workspace_id,
            user_id=principal.user_id,
            key=key,
            request_hash=fingerprint,
        )
        .on_conflict_do_nothing()
        .returning(IdempotencyKey.id)
    )
    if created is None:
        existing = await session.scalar(
            select(IdempotencyKey).where(
                IdempotencyKey.workspace_id == principal.workspace_id,
                IdempotencyKey.user_id == principal.user_id,
                IdempotencyKey.key == key,
            )
        )
        if existing is None or existing.request_hash != fingerprint or existing.response is None:
            raise Conflict(
                "IDEMPOTENCY_CONFLICT", "Dieser Schlüssel wurde bereits für eine andere Anfrage verwendet."
            )
        return existing.response
    result = await action()
    (await session.get_one(IdempotencyKey, created)).response = result
    if changes_demo_state:
        workspace = await session.get_one(Workspace, principal.workspace_id)
        workspace.user_modified_at = system_now()
    return result


class RateLimiter:
    """Sliding window per process. Sufficient for the single API container of this local setup."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window: float = 60.0) -> None:
        now = monotonic()
        hits = self._hits[key]
        while hits and hits[0] <= now - window:
            hits.popleft()
        if len(hits) >= limit:
            raise TooManyRequests("RATE_LIMITED", "Zu viele Anfragen. Bitte versuchen Sie es gleich erneut.")
        hits.append(now)
        if len(self._hits) > 10_000:
            self._hits.clear()


limiter = RateLimiter()
