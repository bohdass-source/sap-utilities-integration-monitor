"""Import of local synthetic JSON lines. Files are read only from the configured import folder."""

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from app.core.config import get_settings
from app.domain.events import EventIn, describe, reported_time


@dataclass(frozen=True)
class LineError:
    line: int
    code: str
    detail: str = ""
    reported_at: datetime | None = None
    digest: str = ""  # identifies the content without keeping anything of it


class ImportRejected(RuntimeError):
    """The whole file is refused before any line is read."""


def resolve_import_file(name: str) -> Path:
    settings = get_settings()
    folder = settings.import_dir.resolve()
    path = (folder / name).resolve()  # resolves links, so a link cannot leave the folder
    if not path.is_relative_to(folder):
        raise ImportRejected("the file is outside the import folder")
    if not path.is_file():
        raise ImportRejected(f"no such file in the import folder: {name}")
    if path.stat().st_size > settings.import_max_bytes:
        raise ImportRejected(f"the file is larger than {settings.import_max_bytes} bytes")
    return path


def read_lines(path: Path, source_key: str) -> Iterator[tuple[int, EventIn | LineError]]:
    """Yields every non-empty line as an event or as an error with line number and code."""
    limit = get_settings().import_max_line_bytes
    with path.open("rb") as file:
        number = 0
        while raw := file.readline(limit + 1):
            number += 1
            if len(raw) > limit:
                content = hashlib.sha256(raw)
                while raw and not raw.endswith(b"\n"):
                    raw = file.readline(limit + 1)
                    content.update(raw)
                yield number, LineError(number, "LINE_TOO_LONG", digest=content.hexdigest()[:12])
                continue
            if not raw.strip():
                continue
            item = _parse(number, raw, source_key)
            if isinstance(item, LineError):
                item = replace(item, digest=hashlib.sha256(raw.strip()).hexdigest()[:12])
            yield number, item


def _parse(number: int, raw: bytes, source_key: str) -> EventIn | LineError:
    try:
        event = EventIn.model_validate_json(raw)
    except ValidationError as error:
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError):  # also thousands of nested brackets
            return LineError(number, "INVALID_JSON")
        return LineError(number, "INVALID_EVENT", describe(error), reported_time(payload))
    if event.source_id != source_key:
        return LineError(number, "SOURCE_MISMATCH", reported_at=event.occurred_at)
    return event


def dump(errors: list[LineError]) -> str:
    rows = ({"line": e.line, "code": e.code, "detail": e.detail} for e in errors)
    return "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
