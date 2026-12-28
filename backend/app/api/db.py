from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.persistence.db import transaction


async def db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """One transaction per request: commit on success, rollback on any error.

    A read sees one snapshot, so a figure and the list below it cannot contradict each other.
    """
    async with transaction() as session:
        if request.method == "GET":
            await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        yield session


# scope="function" commits before the response is sent, so a client never sees an uncommitted success.
DbSession = Annotated[AsyncSession, Depends(db_session, scope="function")]
