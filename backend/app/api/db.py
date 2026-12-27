from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.persistence.db import transaction


async def db_session() -> AsyncIterator[AsyncSession]:
    """One transaction per request: commit on success, rollback on any error."""
    async with transaction() as session:
        yield session


# scope="function" commits before the response is sent, so a client never sees an uncommitted success.
DbSession = Annotated[AsyncSession, Depends(db_session, scope="function")]
