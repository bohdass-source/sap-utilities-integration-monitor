"""Load versioned German runbooks and the de-identified incident archive into the search tables."""

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.persistence.models import HistoricalIncident, Runbook

SECTIONS = {
    "Symptom": "symptom",
    "Anwendung": "applies_when",
    "Prüfschritte": "steps",
    "Wiederherstellung": "recovery",
    "Eskalation": "escalation",
}


def parse_runbook(text: str) -> dict[str, object]:
    head, _, body = text.removeprefix("---\n").partition("\n---\n")
    meta = {key.strip(): value.strip() for key, value in (line.split(":", 1) for line in head.splitlines())}
    title = re.search(r"^# (.+)$", body, re.M)
    parts = re.split(r"^## (.+)$", body, flags=re.M)
    sections = {
        SECTIONS[name.strip()]: content.strip()
        for name, content in zip(parts[1::2], parts[2::2], strict=True)
    }
    if title is None or set(sections) != set(SECTIONS.values()):
        raise ValueError(f"runbook {meta.get('code')} is incomplete")
    steps = re.findall(r"^\d+\. (.+)$", sections["steps"], re.M)
    if not steps:
        raise ValueError(f"runbook {meta['code']} has no steps")
    return {
        **sections,
        "steps": steps,
        "title": title[1].strip(),
        "code": meta["code"],
        "version": int(meta["version"]),
        "rule_codes": [c.strip() for c in meta.get("rule_codes", "").split(",") if c.strip()],
        "valid_from": datetime.fromisoformat(meta["valid_from"]).replace(tzinfo=UTC),
    }


def read_runbooks(directory: Path) -> list[dict[str, object]]:
    return [parse_runbook(path.read_text(encoding="utf-8")) for path in sorted(directory.glob("RB-DE-*.md"))]


async def load_runbooks(session: AsyncSession) -> int:
    rows = [{"id": uuid.uuid4(), **runbook} for runbook in read_runbooks(get_settings().runbooks_dir)]
    if rows:
        await session.execute(
            insert(Runbook).values(rows).on_conflict_do_nothing(index_elements=["code", "version"])
        )
    return len(rows)


async def load_archive(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    path = get_settings().fixtures_dir / "archive" / "historical_incidents.json"
    if not path.exists():
        return 0
    rows = [
        {
            **item,
            "id": uuid.uuid4(),
            "workspace_id": workspace_id,
            "closed_at": datetime.fromisoformat(item["closed_at"]),
        }
        for item in json.loads(path.read_text(encoding="utf-8"))
    ]
    await session.execute(insert(HistoricalIncident).values(rows).on_conflict_do_nothing())
    return len(rows)
