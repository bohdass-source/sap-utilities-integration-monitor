"""Event contract, redaction, state machine, configuration guard and report escaping."""

import json
import os
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.adapters.base import _retry_after
from app.ai.explain import anonymize, intent_of, questions_for
from app.core.config import ROOT, Settings
from app.domain.enums import IncidentStatus, Role
from app.domain.events import EventIn, payload_hash, redact_text
from app.domain.incident_states import TRANSITIONS, allowed_targets
from app.main import create_app
from app.reports.build import cell
from app.services.queries import _buckets
from app.workers import health

EVENT: dict[str, Any] = {
    "schema_version": 1,
    "source_id": "sim-lf-01",
    "event_id": "EV-1",
    "step": "MALO_IDENT_REQUEST",
    "occurred_at": "2026-01-15T10:00:00+01:00",
    "technical_status": "COMPLETED",
}


def test_hash_ignores_key_order_and_time_zone_notation() -> None:
    first = EventIn.model_validate(EVENT)
    other = dict(reversed(EVENT.items())) | {"occurred_at": "2026-01-15T09:00:00Z"}
    assert payload_hash(first) == payload_hash(EventIn.model_validate(other))
    changed = EventIn.model_validate(EVENT | {"malo_id_present": False})
    assert payload_hash(first) != payload_hash(changed)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": 2},
        {"occurred_at": "2026-01-15T10:00:00"},
        {"technical_status": "DONE"},
        {"event_id": "a b"},
        {"event_id": ""},
        {"http_status": 42},
        {"attempt_no": 0},
        {"payload": {"malo": "51238696780"}},
        {"error": "x" * 501},
    ],
)
def test_invalid_shape_is_rejected(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        EventIn.model_validate(EVENT | change)


@pytest.mark.parametrize(
    ("text", "forbidden"),
    [
        ("Authorization: Bearer abcdefgh12345678", "abcdefgh12345678"),
        ("password=hunter2 failed", "hunter2"),
        ("contact kim.muster@example.org", "kim.muster"),
        ("MaLo 51238696780 fehlt", "51238696780"),
        ("Zähler DE0001234567890123456789012345678", "DE0001234567890123456789012345678"),
    ],
)
def test_sensitive_text_is_removed(text: str, forbidden: str) -> None:
    cleaned = redact_text(text)
    assert cleaned is not None
    assert forbidden not in cleaned


def test_harmless_text_is_kept() -> None:
    assert redact_text("Missing Marktlokations-ID") == "Missing Marktlokations-ID"
    assert redact_text(None) is None


def test_identifiers_never_reach_a_model() -> None:
    text = anonymize("Warum hängt PROC-2026-00482 an IF-LF-NB-01 (EV-0482-03, INC-00005)?")
    assert text == "Warum hängt [ID entfernt] an [ID entfernt] ([ID entfernt], [ID entfernt])?"
    assert (
        anonymize("CORR:0482 und 0b0c5a3e-0000-4000-8000-1234567890ab") == "[ID entfernt] und [ID entfernt]"
    )
    assert (
        anonymize("Die MaLo-ID fehlt seit 10:15 Uhr, HTTP 422")
        == "Die MaLo-ID fehlt seit 10:15 Uhr, HTTP 422"
    )


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("Warum ist der Lieferantenwechsel blockiert?", "CAUSE"),
        ("Welche Nachricht fehlt und seit wann warten wir?", "WAITING"),
        ("Ist eine Wiederholung sinnvoll?", "RETRY"),
        ("Welche ähnlichen Fälle wurden bereits gelöst?", "SIMILAR"),
        ("Warum fehlt die MaLo-ID in der Anmeldung?", "CAUSE"),
        ("Warum ist der Fall noch nicht gelöst?", "CAUSE"),
        ("Warum darf ich die Nachricht nicht wiederholen?", "RETRY"),
        ("Wie wird das Wetter?", None),
    ],
)
def test_question_intents(question: str, intent: str | None) -> None:
    assert intent_of(question) == intent


def test_first_question_names_the_process() -> None:
    assert "Lieferantenwechsel" in questions_for("Lieferantenwechsel")[0]
    assert "Vorgang" in questions_for("Messwertübermittlung")[0]


def test_only_consultant_and_admin_close_and_auditor_changes_nothing() -> None:
    closers = {role for (_, target), roles in TRANSITIONS.items() if target == "CLOSED" for role in roles}
    assert closers == {Role.ADMIN, Role.SAP_CONSULTANT}
    for status in IncidentStatus:
        assert allowed_targets(status, Role.AUDITOR) == []
        assert allowed_targets(status, Role.FACHBEREICH) == []
    assert allowed_targets(IncidentStatus.CLOSED, Role.ADMIN) == []


def test_production_refuses_demo_access_and_default_secrets() -> None:
    with pytest.raises(ValueError, match="DEMO_MODE must be false"):
        Settings(environment="production")
    safe = Settings(
        environment="production",
        demo_mode=False,
        demo_user_password="",
        cookie_secure=True,
        source_token_pepper="b7e1f0c25d" * 4,
        database_url="postgresql+asyncpg://app:long-random@db/suim",
    )
    assert not safe.demo_mode


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"source_token_pepper": "local-only"}, "SOURCE_TOKEN_PEPPER"),
        ({"database_url": "postgresql+asyncpg://app:suim@db/suim"}, "DATABASE_URL"),
        ({"database_url": "postgresql+asyncpg://app@db/suim"}, "DATABASE_URL"),
        ({"cookie_secure": False}, "COOKIE_SECURE"),
        ({"demo_user_password": "some-password"}, "DEMO_USER_PASSWORD"),
    ],
)
def test_production_names_every_weak_value(change: dict[str, Any], problem: str) -> None:
    safe: dict[str, Any] = {
        "environment": "production",
        "demo_mode": False,
        "demo_user_password": "",
        "cookie_secure": True,
        "source_token_pepper": "b7e1f0c25d" * 4,
        "database_url": "postgresql+asyncpg://app:long-random@db/suim",
    }
    with pytest.raises(ValueError, match=problem):
        Settings(**(safe | change))


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("MaLo_51238696781", "51238696781"),
        ("MaLo 51 238 696 781", "696 781"),
        ('{"access_token":"eyJabc.def"}', "eyJabc"),
        ('{"password": "geheim1"}', "geheim1"),
        ("client_secret=abcsecret&x=1", "abcsecret"),
        ("Kennwort: geheim1", "geheim1"),
        ("Tel. 0431 5551234", "5551234"),
        ("Tel. +49 431 5551234", "5551234"),
        ("IBAN DE89 3704 0044 0532 0130 00", "0532"),
        ("Zähler 1EMH0012345678", "0012345678"),
        ("de0001234567890123456789012345678", "456789012"),
        ("DE 000123 45678 9012345678 9012345678", "9012345678"),
        ("DE00012345678AB12345678901234567X", "AB1234567"),
        ("ID-51 238 696 781", "696"),
        ("MaLo 5123-8696-781", "8696"),
        ("MaLo Nr.41 373 559 241", "559"),
        ("MaLo-41-373-559-241", "559"),
        ("MaLo-ID-41-373-559-241", "559"),
        ("Passwort: Sommer&2026!x", "2026"),
        ("password=geh;eim123", "eim123"),
        ("token=ab,cdef", "cdef"),
        (r'{"password": "a\"b rest"}', "rest"),
        (r'"{\"password\": \"zwei Worte\"}"', "Worte"),
    ],
)
def test_grouped_and_structured_secrets_are_removed(text: str, secret: str) -> None:
    assert secret not in (redact_text(text) or "")


@pytest.mark.parametrize(
    "text",
    [
        "HTTP 422 nach 3 Versuchen",
        "2026-01-15T10:15:00Z",
        "15.01.2026 10:15",
        "Port 8001, Version 1.2.3",
        "Der Partner hat die fehlende Nachricht erneut gesendet.",
        "Bitte den Fehler im Mapping der MaLo pruefen und danach schliessen",
        "Nach der Korrektur das Lesen erneut starten.",
        "Denkmalschutzbehördenangelegenheiten sind nicht betroffen",
        "Timeout 15.01.2026 504 Gateway",
        "Lauf 2026-01-15 100 Meldungen",
        "MSG-20260115-001",
        "20260115-001",
        "PROC-2026-00482-01",
        "Host 192.168.10.100",
    ],
)
def test_times_and_numbers_are_kept(text: str) -> None:
    assert redact_text(text) == text


def test_retry_after_accepts_both_formats() -> None:
    at = format_datetime(datetime.now(UTC) + timedelta(seconds=20), usegmt=True)
    assert 15 < (_retry_after(httpx.Response(429, headers={"Retry-After": at})) or 0) <= 20
    assert _retry_after(httpx.Response(429, headers={"Retry-After": "7"})) == 7
    assert _retry_after(httpx.Response(429, headers={"Retry-After": "soon"})) is None


@pytest.mark.parametrize("value", ["=1+1", "+1", "-1", "@SUM(A1)", "\t=1", "\r=1", "  =1+1"])
def test_export_cells_cannot_become_formulas(value: str) -> None:
    assert str(cell(value)).startswith("'")


def test_export_keeps_normal_cells() -> None:
    assert cell("Grüße") == "Grüße"
    assert cell(12) == 12


def test_daily_buckets_follow_the_local_calendar_across_the_clock_change() -> None:
    first = datetime(2026, 3, 27, 23, tzinfo=UTC)  # 28 March, 00:00 in Berlin
    days = list(_buckets(first, datetime(2026, 3, 30, 12, tzinfo=UTC), "day"))
    assert [day.hour for day in days] == [23, 23, 22]


def test_liveness_marker_gets_old(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health, "FOLDER", tmp_path)
    assert not health.is_alive("processing")
    health.beat("processing")
    assert health.is_alive("processing")
    os.utime(tmp_path / "suim-processing.alive", (0, 0))
    assert not health.is_alive("processing")


def test_published_api_description_is_current() -> None:
    """The frontend types are generated from this file. Renew it with scripts/export_openapi.py."""
    published = json.loads((ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
    assert published == json.loads(json.dumps(create_app().openapi()))
