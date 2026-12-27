"""Liveness markers. ``python -m app.workers.health <name>...`` fails if one of them is too old."""

import sys
import time
from pathlib import Path

FOLDER = Path("/tmp")  # noqa: S108 - private to the container
MAX_AGE_SECONDS = 180


def beat(name: str) -> None:
    (FOLDER / f"suim-{name}.alive").touch()


def is_alive(name: str) -> bool:
    try:
        return time.time() - (FOLDER / f"suim-{name}.alive").stat().st_mtime < MAX_AGE_SECONDS
    except FileNotFoundError:
        return False


if __name__ == "__main__":
    sys.exit(0 if all(is_alive(name) for name in sys.argv[1:]) else 1)
