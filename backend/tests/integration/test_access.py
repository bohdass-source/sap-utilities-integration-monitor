"""Roles, workspaces and teams: every route checks the server side scope, not the user interface."""

import asyncio
import json
import uuid
from typing import Any

import pytest
from sqlalchemy import select

from app.api import commands, session, stream
from app.auth.principal import resolve
from app.core.config import get_settings
from app.domain.errors import TooManyRequests
from app.persistence.db import transaction
from app.persistence.models import StreamEvent, Workspace
from tests.integration.conftest import PASSWORD, Login, Seed, drain

ROLES = ["admin", "beratung", "support", "fachbereich", "audit"]
SOME_ID = "00000000-0000-0000-0000-000000000001"
FAR = {"expected_version": 1}

# path, method, body, roles that pass the role check
COMMANDS: list[tuple[str, str, dict[str, Any] | None, set[str]]] = [
    (
        "/incidents/INC-99999/assign",
        "POST",
        {"team": "IT-Betrieb", **FAR},
        {"admin", "beratung", "support"},
    ),
    (
        "/incidents/INC-99999/transition",
        "POST",
        {"target": "ACKNOWLEDGED", **FAR},
        {"admin", "beratung", "support"},
    ),
    (
        "/incidents/INC-99999/comments",
        "POST",
        {"text": "Hinweis", **FAR},
        {"admin", "beratung", "support", "fachbereich"},
    ),
    (
        "/incidents/INC-99999/explain",
        "POST",
        {"question": "Warum ist der Vorgang blockiert?"},
        {"admin", "beratung", "support", "fachbereich"},
    ),
    (f"/interfaces/{SOME_ID}/refresh", "POST", None, {"admin", "beratung", "support"}),
    (
        f"/rejected/{SOME_ID}/acknowledge",
        "POST",
        {"reason": "Mindestens zehn"},
        {"admin", "beratung", "support"},
    ),
    (
        f"/observations/{SOME_ID}/link",
        "POST",
        {"process_id": "PROC-X", "reason": "Mindestens zehn", **FAR},
        {"admin", "beratung"},
    ),
    (f"/users/{SOME_ID}", "PATCH", {"role": "AUDITOR", "is_active": True, **FAR}, {"admin"}),
    ("/demo/scenarios/UNKNOWN/advance", "POST", {"expected_step": 1}, {"admin"}),
]


@pytest.mark.parametrize("username", ROLES)
async def test_command_matrix(quick: str, login: Login, username: str) -> None:
    client = await login(username)
    for path, method, body, allowed in COMMANDS:
        response = await client.command(method, path, body)
        expected = 404 if username in allowed else 403
        assert response.status_code == expected, (username, path, response.text)


@pytest.mark.parametrize(
    ("path", "denied"),
    [
        ("/audit", {"fachbereich"}),
        ("/users", {"beratung", "support", "fachbereich", "audit"}),
        ("/interfaces", {"fachbereich"}),
        ("/quarantine", {"fachbereich"}),
        ("/observations/unlinked", {"fachbereich"}),
        ("/demo/scenarios", {"beratung", "support", "fachbereich", "audit"}),
        ("/overview", set()),
        ("/incidents", set()),
        ("/policies", set()),
    ],
)
async def test_read_matrix(quick: str, login: Login, path: str, denied: set[str]) -> None:
    for username in ROLES:
        response = await (await login(username)).get(path)
        assert response.status_code == (403 if username in denied else 200), (username, path)


async def test_everything_needs_a_session(quick: str, login: Login) -> None:
    client = await login(None)
    for path in ("/auth/me", "/overview", "/incidents", "/processes/PROC-2026-00482", "/reports", "/stream"):
        response = await client.get(path)
        assert response.status_code == 401, path
        assert set(response.json()["error"]) == {"code", "message_de", "trace_id", "details"}


async def test_foreign_ids_look_like_unknown_ids(quick: str, isolated: str, login: Login) -> None:
    foreign = await login("nord-admin", isolated)
    client = await login("admin", quick)
    process = (await foreign.ok("/processes"))["items"][0]
    incident = (await foreign.ok("/incidents"))["items"][0]
    message = (await foreign.ok("/messages"))["items"][0]
    interface = (await foreign.ok("/interfaces"))["items"][0]
    report = await foreign.command("POST", "/reports", {"format": "csv", "filters": {}})
    assert report.status_code == 201, report.text
    report_id = report.json()["id"]
    unknown = (await client.get(f"/processes/{uuid.uuid4()}")).json()["error"]
    paths = [
        f"/processes/{process['id']}",
        f"/processes/{process['id']}/timeline",
        f"/incidents/{incident['id']}",
        f"/messages/{message['id']}",
        f"/interfaces/{interface['id']}",
        f"/reports/{report_id}",
        f"/reports/{report_id}/download",
    ]
    for path in paths:
        assert (await foreign.get(path)).status_code == 200, path
        response = await client.get(path)
        assert response.status_code == 404, path
        assert response.json()["error"]["code"] == unknown["code"]
    command = await client.command(
        "POST", f"/incidents/{incident['id']}/assign", {"team": "IT-Betrieb", **FAR}
    )
    assert command.status_code == 404
    assert (await client.command("POST", f"/interfaces/{interface['id']}/refresh")).status_code == 404
    switch = await client.command("POST", "/auth/workspace", {"workspace": isolated})
    assert switch.status_code == 403


async def test_business_role_sees_only_its_team(quick: str, login: Login) -> None:
    everyone = await login("support")
    business = await login("fachbereich")
    mine = (await business.ok("/incidents", page_size=100))["items"]
    every = (await everyone.ok("/incidents", page_size=100))["items"]
    assert mine
    assert {i["owner_team"] for i in mine} == {"Marktkommunikation"}
    assert len(mine) == sum(i["owner_team"] == "Marktkommunikation" for i in every) < len(every)
    hidden = next(i for i in every if i["owner_team"] != "Marktkommunikation")
    assert (await business.get(f"/incidents/{hidden['incident_key']}")).status_code == 404
    assert (await business.get("/processes/PROC-2026-00101")).status_code == 404
    assert (await business.get("/processes/PROC-2026-00482")).status_code == 200
    allowed = {p["process_id"] for p in (await business.ok("/processes", page_size=100))["items"]}
    messages = (await business.ok("/messages", page_size=100))["items"]
    assert {m["process_id"] for m in messages} <= allowed
    figures = (await business.ok("/overview"))["figures"]
    active = (await business.ok("/incidents", status="ACTIVE"))["total"]
    assert figures["active_incidents"] == active


async def test_missing_or_wrong_csrf_changes_nothing(quick: str, login: Login) -> None:
    client = await login("support")
    body = {"team": "IT-Betrieb", **FAR}
    for token in ("", "wrong", (await login("admin")).headers["X-CSRF-Token"]):
        response = await client.command("POST", "/incidents/INC-1/assign", body, **{"X-CSRF-Token": token})
        assert response.status_code == 403, token


async def test_session_cookie_is_protected(quick: str, login: Login) -> None:
    client = await login(None)
    response = await client.post(
        "/auth/login", json={"username": "admin", "password": PASSWORD, "workspace": quick}
    )
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    wrong = await client.post("/auth/login", json={"username": "admin", "password": "wrong-password-1"})
    unknown = await client.post("/auth/login", json={"username": "nobody", "password": "wrong-password-1"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message_de"] == unknown.json()["error"]["message_de"]


async def test_logout_ends_the_session(quick: str, login: Login) -> None:
    client = await login("audit")
    cookies = dict(client.cookies)
    assert (await client.command("POST", "/auth/logout")).status_code == 200
    client.cookies.update(cookies)
    assert (await client.get("/auth/me")).status_code == 401


async def test_deactivated_user_loses_access_at_once(seed_quick: Seed, login: Login) -> None:
    workspace = await seed_quick()
    admin = await login("admin", workspace)
    name = f"temp-{uuid.uuid4().hex[:8]}"
    created = await admin.command(
        "POST",
        "/users",
        {"username": name, "display_name": "Temp Test", "password": "temporary-test-1", "role": "IT_SUPPORT"},
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]
    user = await login(name, workspace, "temporary-test-1")
    assert (await user.get("/overview")).status_code == 200
    change = {"role": "IT_SUPPORT", "is_active": False, "expected_version": 1}
    assert (await admin.command("PATCH", f"/users/{user_id}", change)).status_code == 200
    assert (await user.get("/overview")).status_code == 401
    again = await user.post("/auth/login", json={"username": name, "password": "temporary-test-1"})
    assert again.status_code == 401
    assert "temporary-test-1" not in (await admin.get("/audit", params={"page_size": 100})).text


async def test_last_administration_cannot_be_removed(seed_quick: Seed, login: Login) -> None:
    admin = await login("admin", await seed_quick())
    [me] = [u for u in (await admin.ok("/users"))["items"] if u["username"] == "admin"]
    body = {"role": "AUDITOR", "is_active": True, "expected_version": me["version"]}
    response = await admin.command("PATCH", f"/users/{me['id']}", body)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "LAST_ADMIN"


async def test_commands_are_idempotent_and_versioned(seed_quick: Seed, login: Login) -> None:
    workspace = await seed_quick()
    client = await login("support", workspace)
    detail = await client.ok("/processes/PROC-2026-00482")
    incident = detail["incidents"][0]
    path = f"/incidents/{incident['incident_key']}/assign"
    body = {"team": "IT-Betrieb", "expected_version": incident["version"]}
    key = {"Idempotency-Key": uuid.uuid4().hex}
    twins = await asyncio.gather(*(client.command("POST", path, body, **key) for _ in range(5)))
    assert {t.status_code for t in twins} == {200}
    assert len({t.text for t in twins}) == 1
    history = (await client.ok(f"/incidents/{incident['incident_key']}"))["events"]
    assert sum(entry["kind"] == "ASSIGNED" for entry in history) == 1
    other = await client.command("POST", path, body | {"team": "IT-Support"}, **key)
    assert other.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    stale = await client.command("POST", path, body)
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"


async def test_reading_again_sends_nothing_and_opens_no_second_incident(
    seed_quick: Seed, login: Login
) -> None:
    client = await login("support", await seed_quick())
    [paused] = [i for i in (await client.ok("/interfaces"))["items"] if i["source"] == "sim-msb-02"]
    before = await client.ok("/incidents", code="COLLECT_UNAUTHORIZED")
    assert (await client.command("POST", f"/interfaces/{paused['id']}/refresh")).status_code == 200
    await drain()
    after = await client.ok("/incidents", code="COLLECT_UNAUTHORIZED")
    assert after["total"] == before["total"] == 1
    assert after["items"][0]["occurrence_count"] == before["items"][0]["occurrence_count"] + 1
    assert (await client.ok("/processes/PROC-2026-00106"))["monitor_send_count"] == 0


async def test_invalid_input_is_answered_without_repeating_it(quick: str, login: Login) -> None:
    client = await login("support")
    response = await client.get("/incidents", params={"priority": "<script>alert(1)</script>"})
    assert response.status_code == 422
    assert "script" not in response.text
    assert (await client.get("/incidents", params={"nonsense": "1"})).status_code == 422
    assert (await client.get("/processes/' OR 1=1 --")).status_code == 404
    large = await client.command("POST", "/incidents/INC-1/comments", {"text": "x" * 70_000, **FAR})
    assert large.status_code == 413

    async def chunks() -> Any:
        yield b"{}"

    assert (await client.post("/auth/login", content=chunks())).status_code == 411


async def test_probes_and_disabled_demo(
    app: Any, quick: str, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.main import create_app

    client = await login(None)
    assert (await client.get("http://test/health")).json() == {"status": "ok"}
    assert (await client.get("http://test/ready")).json()["status"] == "ready"
    metrics = (await client.get("http://test/metrics")).text
    assert "PROC-" not in metrics
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    paths = create_app().openapi()["paths"]
    assert not [path for path in paths if "/demo/" in path]


# --- live updates ---------------------------------------------------------------------------------


class Connection:
    def __init__(self, rounds: int) -> None:
        self.rounds = rounds

    async def is_disconnected(self) -> bool:
        self.rounds -= 1
        return self.rounds < 0


async def listen(client: Any, change: Any, rounds: int = 2) -> list[str]:
    token = client.cookies[get_settings().cookie_name]
    async with transaction() as session:
        principal = await resolve(session, token)
        assert principal
        start = await session.scalar(select(StreamEvent.id).order_by(StreamEvent.id.desc()).limit(1))
    await change()
    connection: Any = Connection(rounds)
    return [text async for text in stream._events(connection, token, principal, start or 0)]


async def test_stream_carries_only_visible_ids(
    quick: str, isolated: str, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stream, "POLL_SECONDS", 0)
    support = await login("support")
    every = (await support.ok("/incidents", page_size=100))["items"]
    mine = next(i["id"] for i in every if i["owner_team"] == "Marktkommunikation")
    hidden = next(i["id"] for i in every if i["owner_team"] != "Marktkommunikation")
    foreign = (await (await login("nord-admin", isolated)).ok("/incidents"))["items"][0]["id"]

    async def change() -> None:
        async with transaction() as session:
            rows = await session.execute(select(Workspace.key, Workspace.id))
            ids = {key: workspace_id for key, workspace_id in rows}
            for key, object_id in ((quick, mine), (quick, hidden), (isolated, foreign)):
                session.add(
                    StreamEvent(workspace_id=ids[key], kind="incident", object_id=uuid.UUID(object_id))
                )

    for username, expected in (("fachbereich", {mine}), ("support", {mine, hidden})):
        texts = await listen(await login(username), change)
        changes = [json.loads(t.split("data: ")[1]) for t in texts if t.startswith("event: change")]
        assert {c["id"] for c in changes} == expected
        assert all(set(c) == {"kind", "id"} for c in changes)


async def test_stream_ends_when_the_session_ends(
    quick: str, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stream, "POLL_SECONDS", 0)
    monkeypatch.setattr(stream, "REAUTHORIZE_EVERY", 1)
    client = await login("audit")

    async def logout() -> None:
        assert (await client.command("POST", "/auth/logout")).status_code == 200

    texts = await listen(client, logout, rounds=50)
    assert texts[-1].startswith("event: unauthorized")


async def test_login_attempts_are_limited_per_user(
    login: Login, quick: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = await login("support", quick)
    monkeypatch.setattr(get_settings(), "login_rate_per_minute", 3)
    monkeypatch.setattr(session, "limiter", commands.RateLimiter())  # without attempts of other tests
    body = {"username": "limit-probe", "password": "wrong-password", "workspace": quick}
    answers = [(await client.post("/auth/login", json=body)).status_code for _ in range(4)]
    assert answers == [401, 401, 401, 429]


def test_limiter_forgets_attempts_after_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    monkeypatch.setattr(commands, "monotonic", lambda: now[0])
    limiter = commands.RateLimiter()
    for _ in range(2):
        limiter.check("a", 2)
    with pytest.raises(TooManyRequests):
        limiter.check("a", 2)
    limiter.check("b", 2)
    now[0] = 60.0
    limiter.check("a", 2)
