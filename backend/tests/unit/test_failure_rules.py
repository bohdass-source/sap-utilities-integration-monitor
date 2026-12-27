"""Every event rule of the catalogue: it fires on its own signal and stays silent on a healthy one."""

from datetime import UTC, datetime

import pytest

from app.domain.catalog import get_rule, load_catalog
from app.domain.enums import BusinessOutcome as Out
from app.domain.enums import TechnicalStatus as Tech
from app.domain.projection import Obs, classify_failure
from app.domain.steps import STEPS

AT = datetime(2026, 1, 15, 9, 0, tzinfo=UTC)
FAILED = {"technical_status": Tech.FAILED}

STEP_OF_CODE = {
    "METER": "MESSWERT_PROCESSED",
    "MISSING_MELO_ID": "MESSWERT_RECEIVED",
    "MISSING_MALO_ID": "LIEFERBEGINN_SUBMIT",
    "MALO": "MALO_IDENT_RESPONSE",
    "SUPPLY": "LIEFERBEGINN_CONFIRM",
    "MASTER": "STAMMDATEN_CONFIRM",
}


def classify(step: str, **fields: object) -> str | None:
    values: dict[str, object] = {"technical_status": Tech.COMPLETED, **fields}
    return classify_failure(Obs("E", step, AT, **values), STEPS.get(step))  # type: ignore[arg-type]


def step_for(code: str) -> str:
    return next(
        (step for prefix, step in STEP_OF_CODE.items() if code.startswith(prefix)), "STAMMDATEN_SUBMIT"
    )


EVENT_RULES = [rule.code for rule in load_catalog().rules if rule.trigger == "event"]


@pytest.mark.parametrize("code", [code for code in EVENT_RULES if code != "UNKNOWN_CAUSE"])
def test_reported_code_is_recognized(code: str) -> None:
    assert classify(step_for(code), error_code=code, **FAILED) == code


@pytest.mark.parametrize("step", sorted(STEPS))
def test_healthy_event_raises_nothing(step: str) -> None:
    positive = STEPS[step].positive
    outcome = positive[0] if positive else None
    assert classify(step, business_outcome=outcome, malo_id_present=True, melo_id_present=True) is None


@pytest.mark.parametrize(
    ("step", "fields", "expected"),
    [
        ("LIEFERBEGINN_SUBMIT", {"malo_id_present": False}, "MISSING_MALO_ID"),
        ("MESSWERT_RECEIVED", {"melo_id_present": False}, "MISSING_MELO_ID"),
        ("MESSWERT_RECEIVED", {"melo_id_present": None}, None),
        ("MALO_IDENT_RESPONSE", {"business_outcome": Out.AMBIGUOUS}, "MALO_AMBIGUOUS"),
        ("MALO_IDENT_RESPONSE", {"business_outcome": Out.NOT_FOUND}, "MALO_NOT_FOUND"),
        (
            "MALO_IDENT_RESPONSE",
            {"business_outcome": Out.IDENTIFIED, "malo_id_present": False},
            "MALO_AMBIGUOUS",
        ),
        ("LIEFERBEGINN_CONFIRM", {"business_outcome": Out.REJECTED}, "SUPPLY_START_REJECTED"),
        ("STAMMDATEN_SUBMIT", {**FAILED, "http_status": 503}, "PARTNER_ENDPOINT_UNAVAILABLE"),
        ("STAMMDATEN_SUBMIT", {**FAILED, "http_status": 504}, "PARTNER_TIMEOUT"),
        ("STAMMDATEN_SUBMIT", {**FAILED, "http_status": 500}, "UNKNOWN_CAUSE"),
        ("STAMMDATEN_SUBMIT", {**FAILED, "error_code": "NEVER_SEEN"}, "UNKNOWN_CAUSE"),
        # A code of another trigger, such as a source outage, cannot be claimed by an event.
        ("STAMMDATEN_SUBMIT", {**FAILED, "error_code": "COLLECT_UNAUTHORIZED"}, "UNKNOWN_CAUSE"),
        ("STAMMDATEN_SUBMIT", {"technical_status": Tech.RETRY, "http_status": 503}, None),
        ("NEW_UNKNOWN_STEP", {}, None),
    ],
)
def test_classification(step: str, fields: dict[str, object], expected: str | None) -> None:
    assert classify(step, **fields) == expected


def test_catalogue_is_complete_and_never_allows_resending() -> None:
    rules = load_catalog().rules
    assert len({rule.code for rule in rules}) == len(rules) == 25
    for rule in rules:
        assert rule.next_steps_de, rule.code
        assert rule.runbook_id, rule.code
        if rule.trigger != "source":
            assert not rule.read_retry_allowed, rule.code
    assert get_rule("UNKNOWN_CAUSE").hypothesis_de is None
