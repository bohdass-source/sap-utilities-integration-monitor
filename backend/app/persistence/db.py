from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

_engine: AsyncEngine | None = None
_factory: async_sessionmaker[AsyncSession] | None = None
_snapshots: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    global _engine, _factory
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            pool_size=settings.db_pool_size,
            max_overflow=5,
            pool_pre_ping=True,
            hide_parameters=True,  # values must not reach a log through an error message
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


@asynccontextmanager
async def snapshot() -> AsyncIterator[AsyncSession]:
    """Read only, one consistent state for several queries inside a request that also writes.

    It has a small pool of its own: such a request already holds a connection of the main pool, and waiting
    there for a second one could block all of them.
    """
    global _snapshots
    if _snapshots is None:
        _snapshots = create_async_engine(
            get_settings().database_url,
            pool_size=2,
            max_overflow=0,
            pool_pre_ping=True,
            hide_parameters=True,
            isolation_level="REPEATABLE READ",
        )
    async with AsyncSession(_snapshots, expire_on_commit=False) as session, session.begin():
        yield session


async def dispose_engine() -> None:
    global _engine, _factory, _snapshots
    for engine in (_engine, _snapshots):
        if engine is not None:
            await engine.dispose()
    _engine = _factory = _snapshots = None
