"""First administrator of an installation without demo data."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.core.clock import system_now
from app.core.security import hash_password
from app.domain.enums import Role
from app.persistence.db import transaction
from app.persistence.models import Membership, PolicyVersion, User, Workspace
from app.services import audit
from app.services.knowledge import load_runbooks


async def create_admin(workspace_key: str, display_name: str, username: str, password: str) -> None:
    if len(password) < 12:
        raise RuntimeError("the password needs at least 12 characters")
    async with transaction() as session:
        if await session.scalar(select(User.id).where(User.username == username)):
            raise RuntimeError(f"user '{username}' already exists")
        workspace = await session.scalar(select(Workspace).where(Workspace.key == workspace_key))
        if workspace is None:
            workspace = Workspace(
                id=uuid.uuid4(), key=workspace_key, name=workspace_key, clock_mode="system", demo_releases=[]
            )
            session.add(workspace)
            await session.flush()
            session.add(
                PolicyVersion(
                    id=uuid.uuid4(),
                    workspace_id=workspace.id,
                    version=1,
                    warn_after_seconds=600,
                    breach_after_seconds=900,
                    escalate_after_seconds=3600,
                    valid_from=datetime(2020, 1, 1, tzinfo=UTC),
                    note="Interne Regel ohne Bezug zu gesetzlichen Fristen",
                )
            )
        user = User(
            id=uuid.uuid4(),
            username=username,
            display_name=display_name,
            password_hash=hash_password(password),
        )
        session.add(user)
        await session.flush()
        session.add(
            Membership(workspace_id=workspace.id, user_id=user.id, role=Role.ADMIN, is_active=True, version=1)
        )
        await load_runbooks(session)
        audit.record(
            session,
            workspace.id,
            audit.Actor("CLI", "SYSTEM"),
            "user.created",
            "user",
            username,
            system_now(),
        )
