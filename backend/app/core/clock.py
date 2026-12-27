"""Workspace clocks. Demo workspaces run on a stored, controllable time; live ones on the system clock."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.persistence.models import Workspace

BERLIN = ZoneInfo("Europe/Berlin")


def system_now() -> datetime:
    return datetime.now(UTC)


def workspace_now(workspace: Workspace) -> datetime:
    if workspace.clock_mode == "demo":
        assert workspace.demo_now is not None
        return workspace.demo_now
    return system_now()
