from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

_engine: AsyncEngine | None = None
_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine, _factory
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url, pool_size=settings.db_pool_size, max_overflow=5, pool_pre_ping=True
        )
        _factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def new_session() -> AsyncSession:
    get_engine()
    assert _factory is not None
    return _factory()


@asynccontextmanager
async def transaction() -> AsyncIterator[AsyncSession]:
    async with new_session() as session, session.begin():
        yield session


async def dispose_engine() -> None:
    global _engine, _factory
    if _engine is not None:
        await _engine.dispose()
    _engine = _factory = None
