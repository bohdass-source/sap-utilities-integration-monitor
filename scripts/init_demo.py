"""Create the local .env with random secrets. Standard library only; an existing .env is never changed."""

import os
import secrets
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / ".env"
SECRETS = {"POSTGRES_PASSWORD": 24, "SOURCE_TOKEN_PEPPER": 32, "SIMULATOR_TOKEN": 24, "DEMO_USER_PASSWORD": 9}
PORTS = {"WEB_PORT": 3000, "API_PORT": 8000, "GRAFANA_PORT": 3002}


def is_free(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.3)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            return False
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def free_port(preferred: int, taken: set[int]) -> int:
    return next(p for p in range(preferred, preferred + 200) if p not in taken and is_free(p))


def read(path: Path) -> dict[str, str]:
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def create() -> None:
    lines = []
    ports: set[int] = set()
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        name = line.split("=", 1)[0]
        if name in SECRETS:
            line = f"{name}={secrets.token_hex(SECRETS[name])}"
        elif name in PORTS:
            port = free_port(PORTS[name], ports)
            ports.add(port)
            line = f"{name}={port}"
        lines.append(line)
    # "x" fails if the file appeared in the meantime; 0600 keeps it private from the first byte on.
    descriptor = os.open(TARGET, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")


def main() -> int:
    if TARGET.exists():
        print(".env already exists and was not changed.")
        present = read(TARGET)
        # Without demo mode there are no demo accounts and therefore no password for them.
        demo = present.get("DEMO_MODE", "true").strip().lower() not in {"false", "0", "no", "off"}
        needed = [name for name in SECRETS if demo or name != "DEMO_USER_PASSWORD"]
        missing = [name for name in needed if not present.get(name)]
        if missing:
            print(f"These values are empty and must be set: {', '.join(missing)}")
            return 1
    else:
        create()
        print("Created .env with new random secrets.")
    values = read(TARGET)
    print(f"Application: http://127.0.0.1:{values.get('WEB_PORT', 3000)}")
    print(f"API docs:    http://127.0.0.1:{values.get('API_PORT', 8000)}/docs")
    print("Sign in as admin, beratung, support, fachbereich or audit in the workspace 'quick'.")
    print("The password is DEMO_USER_PASSWORD in the file .env.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
