"""Normalized event contract (schema_version 1).

This is the contract of the local simulator, not an SAP or EDI@Energy format. ``null`` means "the source
did not report it" and is kept distinct from an explicit ``false``.
"""

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
)

from app.domain.enums import BusinessOutcome, MarketRole, ProcessType, TechnicalStatus

ExternalId = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9._:#/-]+$")]

MAX_VERSION = 2**31 - 1


def _business_time(value: datetime) -> datetime:
    if not 2000 <= value.year <= 2100:
        raise ValueError("only years from 2000 to 2100 are supported")
    return value.astimezone(UTC)


def _storable(value: str) -> str:
    if "\x00" in value:  # PostgreSQL cannot store it
        raise ValueError("NUL characters are not allowed")
    return value


BusinessTime = Annotated[AwareDatetime, AfterValidator(_business_time)]
FreeText = Annotated[str, AfterValidator(_storable)]


class EventIn(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "examples": [
                {
                    "schema_version": 1,
                    "source_id": "partner-01",
                    "event_id": "EVT-1001",
                    "message_id": "MSG-1001",
                    "operation_id": "OP-1001",
                    "process_id": "PROC-DEMO-1001",
                    "process_type": "Lieferantenwechsel",
                    "step": "LIEFERBEGINN_SUBMIT",
                    "sender_role": "LF",
                    "receiver_role": "NB",
                    "occurred_at": "2026-01-15T10:05:00+01:00",
                    "technical_status": "COMPLETED",
                    "http_status": 200,
                }
            ]
        },
    )

    schema_version: Literal[1]
    source_id: ExternalId
    event_id: ExternalId
    message_id: ExternalId | None = None
    operation_id: ExternalId | None = None
    correlation_id: ExternalId | None = None
    process_id: ExternalId | None = None
    process_type: ProcessType | None = None
    step: Annotated[str, Field(min_length=1, max_length=60, pattern=r"^[A-Z0-9_]+$")]
    interface_id: ExternalId | None = None
    sender_role: MarketRole | None = None
    receiver_role: MarketRole | None = None
    sender_partner_id: ExternalId | None = None
    receiver_partner_id: ExternalId | None = None
    occurred_at: BusinessTime
    source_version: Annotated[int, Field(ge=0, le=MAX_VERSION)] | None = None
    message_version: Annotated[int, Field(ge=1, le=MAX_VERSION)] | None = None
    technical_status: TechnicalStatus
    raw_status: Annotated[FreeText, Field(max_length=60)] | None = None
    business_outcome: BusinessOutcome | None = None
    http_status: Annotated[int, Field(ge=100, le=599)] | None = None
    error_code: Annotated[str, Field(max_length=60, pattern=r"^[A-Z0-9_-]+$")] | None = None
    error: Annotated[FreeText, Field(max_length=500)] | None = None
    malo_id_present: bool | None = None
    melo_id_present: bool | None = None
    attempt_no: Annotated[int, Field(ge=1, le=1000)] | None = None


_TIME: TypeAdapter[datetime] = TypeAdapter(BusinessTime)


def describe(error: ValidationError) -> str:
    """Field name and error type only; the rejected value may be sensitive."""
    first = error.errors(include_input=False, include_context=False)[0]
    # An unknown field name was chosen by the sender, so it is not repeated either.
    field = "" if first["type"] == "extra_forbidden" else ".".join(map(str, first["loc"]))
    return f"{field}: {first['type']}".removeprefix(": ")


def reported_time(payload: Any) -> datetime | None:
    try:
        return _TIME.validate_python(payload["occurred_at"])
    except (KeyError, TypeError, ValidationError):
        return None


def canonical_payload(event: EventIn) -> dict[str, Any]:
    return event.model_dump(mode="json")


def payload_hash(event: EventIn) -> str:
    """Hash of the validated content: key order and time-zone notation do not influence it."""
    body = json.dumps(canonical_payload(event), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


_DATE = (
    r"\d{1,2}([ .-])\d{1,2}\1(?:19|20)\d\d|(?:19|20)\d\d([ .-]?)(?:0[1-9]|1[0-2])\2(?:0[1-9]|[12]\d|3[01])"
)
_OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
_IP = rf"{_OCTET}(?:\.{_OCTET}){{3}}(?![\d.])"
_REDACTIONS = (
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [entfernt]"),
    (
        # Also JSON ("access_token": "..."), even inside a string, and form fields (client_secret=...).
        # Without quotes nobody knows which character ends a secret, so everything up to the next space goes.
        re.compile(
            r"(?i)([\w-]*(?:password|passwort|kennwort|token|secret|api[_-]?key|authorization))(?:\\*[\"'])?"
            r"\s*[=:]\s*"
            r"(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|\\+([\"']).*?\\+\2|\S+)"
        ),
        r"\1=[entfernt]",
    ),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[E-Mail entfernt]"),
    # People write identifiers in groups. The digits at the start tell a MeLo-ID from ordinary words, because
    # "der", "den" or "des" and the text behind them look the same if spaces do not count.
    (
        re.compile(
            r"(?i)(?<![A-Z0-9])DE"
            r"(?:(?=[A-Z]*\d)[0-9A-Z]{31}|(?:[ .-]?\d){11}(?:[ .-]?[0-9A-Z]){20})(?![A-Z0-9])"
        ),
        "[MeLo-ID entfernt]",
    ),
    (re.compile(r"(?i)(?<![A-Z0-9])DE\d{2}(?: ?\d){18}(?!\d)"), "[IBAN entfernt]"),
    (re.compile(r"(?i)(?<![A-Z0-9])\d[A-Z]{3}\d{10}(?!\d)"), "[Zählernummer entfernt]"),
    (re.compile(r"(?<![\w+])(?:\+|00)[1-9]\d{0,2}(?:[ /()-]{0,2}\d){7,12}(?!\d)"), "[Telefon entfernt]"),
    (re.compile(r"(?<![\w.:-])0[1-9]\d{1,4}(?: ?[/-] ?| )\d(?:[ -]?\d){3,9}(?!\d)"), "[Telefon entfernt]"),
    (re.compile(r"(?<!\d)\d{11}(?!\d)"), "[MaLo-ID entfernt]"),
    # In groups with one kind of separator. Dates, network addresses and message numbers look alike.
    (
        re.compile(
            r"(?i)(?<!\d)(?<!\d[.-])(?!(?<=-)(?<!malo-)(?<!id-)(?<!nr-)\d+-)"
            rf"(?!{_DATE})(?!{_IP})(?=\d+([ .-]))[1-9](?:\3?\d){{10}}(?!\d)"
        ),
        "[MaLo-ID entfernt]",
    ),
)


def redact_text(value: str | None) -> str | None:
    """Remove credentials, contact data and metering identifiers from free text before it is stored."""
    if value is None:
        return None
    for pattern, replacement in _REDACTIONS:
        value = pattern.sub(replacement, value)
    return value
