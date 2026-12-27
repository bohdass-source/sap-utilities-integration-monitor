"""Normalized event contract (schema_version 1).

This is the contract of the local simulator, not an SAP or EDI@Energy format. ``null`` means "the source
did not report it" and is kept distinct from an explicit ``false``.
"""

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import BusinessOutcome, MarketRole, ProcessType, TechnicalStatus

ExternalId = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9._:#/-]+$")]


class EventIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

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
    occurred_at: AwareDatetime
    source_version: Annotated[int, Field(ge=0)] | None = None
    message_version: Annotated[int, Field(ge=1)] | None = None
    technical_status: TechnicalStatus
    raw_status: Annotated[str, Field(max_length=60)] | None = None
    business_outcome: BusinessOutcome | None = None
    http_status: Annotated[int, Field(ge=100, le=599)] | None = None
    error_code: Annotated[str, Field(max_length=60, pattern=r"^[A-Z0-9_-]+$")] | None = None
    error: Annotated[str, Field(max_length=500)] | None = None
    malo_id_present: bool | None = None
    melo_id_present: bool | None = None
    attempt_no: Annotated[int, Field(ge=1, le=1000)] | None = None

    @field_validator("occurred_at")
    @classmethod
    def _to_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


def canonical_payload(event: EventIn) -> dict[str, Any]:
    return event.model_dump(mode="json")


def payload_hash(event: EventIn) -> str:
    """Hash of the validated content: key order and time-zone notation do not influence it."""
    body = json.dumps(canonical_payload(event), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


_REDACTIONS = (
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [entfernt]"),
    (
        re.compile(r"(?i)\b(password|passwort|token|secret|api[_-]?key|authorization)\b\s*[=:]\s*\S+"),
        r"\1=[entfernt]",
    ),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[E-Mail entfernt]"),
    (re.compile(r"\bDE\d{31}\b|\bDE[0-9A-Z]{31}\b"), "[MeLo-ID entfernt]"),
    (re.compile(r"\b\d{11}\b"), "[MaLo-ID entfernt]"),
)


def redact_text(value: str | None) -> str | None:
    """Remove credentials, contact data and metering identifiers from free text before it is stored."""
    if value is None:
        return None
    for pattern, replacement in _REDACTIONS:
        value = pattern.sub(replacement, value)
    return value
