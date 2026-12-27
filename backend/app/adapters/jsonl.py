"""Import of local synthetic JSON lines. Files are read only from the configured import folder."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.core.config import get_settings
from app.domain.events import EventIn


@dataclass(frozen=True)
class LineError:
    line: int
    code: str
    detail: str = ""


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
                while raw and not raw.endswith(b"\n"):
                    raw = file.readline(limit + 1)
                yield number, LineError(number, "LINE_TOO_LONG")
                continue
            if not raw.strip():
                continue
            yield number, _parse(number, raw, source_key)


def _parse(number: int, raw: bytes, source_key: str) -> EventIn | LineError:
    try:
        event = EventIn.model_validate_json(raw)
    except ValidationError as error:
        first = error.errors()[0]
        if first["type"] == "json_invalid":
            return LineError(number, "INVALID_JSON")
        # Field name and error type only; the rejected value may be sensitive.
        return LineError(number, "INVALID_EVENT", f"{'.'.join(map(str, first['loc']))}: {first['type']}")
    if event.source_id != source_key:
        return LineError(number, "SOURCE_MISMATCH")
    return event


def dump(errors: list[LineError]) -> str:
    return "\n".join(json.dumps(e.__dict__, ensure_ascii=False) for e in errors)
