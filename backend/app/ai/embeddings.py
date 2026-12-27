"""Optional meaning-based search with a local model. Without it, full-text search does the whole job."""

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.providers import ProviderError, _post
from app.core.config import get_settings
from app.persistence.models import EMBEDDING_DIM, Runbook


def is_enabled() -> bool:
    settings = get_settings()
    return settings.semantic_search_enabled and bool(settings.ollama_url)


async def embed(texts: list[str], transport: httpx.AsyncBaseTransport | None = None) -> list[list[float]]:
    settings = get_settings()
    async with httpx.AsyncClient(
        base_url=settings.ollama_url, timeout=settings.ai_timeout_seconds, transport=transport
    ) as client:
        body = await _post(client, "/api/embed", {"model": settings.embedding_model, "input": texts})
    vectors = body.get("embeddings")
    if (
        not isinstance(vectors, list)
        or len(vectors) != len(texts)
        or any(not isinstance(v, list) or len(v) != EMBEDDING_DIM for v in vectors)
    ):
        raise ProviderError("INVALID_OUTPUT")
    return vectors


async def index_runbooks(session: AsyncSession, *, everything: bool = False) -> int:
    """Runs on request only (``knowledge embed``). ``everything`` is for a change of the model."""
    statement = select(Runbook).order_by(Runbook.code, Runbook.version)
    if not everything:
        statement = statement.where(Runbook.embedding.is_(None))
    rows = list(await session.scalars(statement))
    for start in range(0, len(rows), 16):
        part = rows[start : start + 16]
        texts = [f"{r.title}\n{r.symptom}\n{r.applies_when}\n{' '.join(r.steps)}" for r in part]
        for row, vector in zip(part, await embed(texts), strict=True):
            row.embedding = vector
    return len(rows)
