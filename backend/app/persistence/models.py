"""PostgreSQL schema. All timestamps are UTC, internal keys are UUIDs, external identifiers are strings.

Merged entities (see docs/architecture.md): ``assignments`` keeps history while the current owner is
denormalized on ``incidents``; quarantine is its own table because the first version stays in ``inbox``.
"""

import uuid
from datetime import datetime
from typing import Any, ClassVar

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 1024


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {
        datetime: DateTime(timezone=True),
        uuid.UUID: UUID(as_uuid=True),
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
        list[str]: ARRAY(String),
        list[uuid.UUID]: ARRAY(UUID(as_uuid=True)),
        str: Text,
    }


class Id:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)


class Scoped(Id):
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"))


class Workspace(Id, Base):
    __tablename__ = "workspaces"
    key: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    clock_mode: Mapped[str] = mapped_column(default="system")  # system | demo
    demo_now: Mapped[datetime | None]
    profile: Mapped[str | None]
    seed: Mapped[int | None]
    demo_releases: Mapped[list[str]] = mapped_column(server_default="{}", default=list)
    incident_seq: Mapped[int] = mapped_column(default=0, server_default="0")
    seeded_at: Mapped[datetime | None]
    user_modified_at: Mapped[datetime | None]
    __table_args__ = (
        CheckConstraint("clock_mode = 'system' OR demo_now IS NOT NULL", name="ck_workspace_clock"),
    )


class User(Id, Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(unique=True)
    display_name: Mapped[str]
    password_hash: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Membership(Scoped, Base):
    __tablename__ = "memberships"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str]
    team: Mapped[str | None]
    # Per workspace: an administrator can never lock an account out of another tenant.
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)


class Session(Id, Base):
    __tablename__ = "sessions"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"))
    token_hash: Mapped[str] = mapped_column(unique=True)
    csrf_token: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]


class Source(Scoped, Base):
    __tablename__ = "sources"
    source_key: Mapped[str]
    name: Mapped[str]
    system_kind: Mapped[str]
    adapter: Mapped[str]  # demo | push | jsonl | cloud_integration
    token_hash: Mapped[str | None] = mapped_column(unique=True)
    collection_state: Mapped[str] = mapped_column(default="ACTIVE")
    stale_after_seconds: Mapped[int] = mapped_column(default=3600)
    last_attempt_at: Mapped[datetime | None]
    last_success_at: Mapped[datetime | None]
    last_error_code: Mapped[str | None]
    last_http_status: Mapped[int | None]
    outage_since: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("workspace_id", "source_key"),)


class Partner(Scoped, Base):
    __tablename__ = "partners"
    partner_key: Mapped[str]
    name: Mapped[str]
    role: Mapped[str | None]  # None: the source did not report it
    __table_args__ = (UniqueConstraint("workspace_id", "partner_key"),)


class Interface(Scoped, Base):
    __tablename__ = "interfaces"
    interface_key: Mapped[str]
    name: Mapped[str]
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"))
    sender_role: Mapped[str | None]
    receiver_role: Mapped[str | None]
    __table_args__ = (UniqueConstraint("workspace_id", "interface_key"),)


class Checkpoint(Scoped, Base):
    __tablename__ = "checkpoints"
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), unique=True)
    cursor: Mapped[str | None]
    high_water: Mapped[int] = mapped_column(BigInteger, default=0)
    watermark_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class FetchAttempt(Scoped, Base):
    __tablename__ = "fetch_attempts"
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"))
    run_id: Mapped[uuid.UUID]
    attempt_no: Mapped[int]
    outcome: Mapped[str]  # OK | RETRYABLE | REJECTED | INVALID
    http_status: Mapped[int | None]
    items: Mapped[int] = mapped_column(default=0)
    at: Mapped[datetime]
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (Index("ix_fetch_attempts_source", "source_id", "recorded_at"),)


class RejectedEntry(Scoped, Base):
    """An entry that was read but does not fit the contract. It may have been the awaited reply, so it
    limits the observation horizon until somebody acknowledges it. The content itself is never stored."""

    __tablename__ = "rejected_entries"
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"))
    reference: Mapped[str]  # position in the source or line of a file
    error: Mapped[str]  # field name and error type only
    occurred_at: Mapped[datetime]  # as reported, otherwise the oldest time the entry can stand for
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    acknowledged_at: Mapped[datetime | None]
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    __table_args__ = (
        UniqueConstraint("source_id", "reference"),
        Index("ix_rejected_open", "workspace_id", postgresql_where=text("acknowledged_at IS NULL")),
    )


class InboxEvent(Scoped, Base):
    __tablename__ = "inbox"
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"))
    event_id: Mapped[str]
    payload_hash: Mapped[str]
    payload: Mapped[dict[str, Any]]
    received_at: Mapped[datetime]
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    redelivery_count: Mapped[int] = mapped_column(default=0)
    last_redelivery_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("workspace_id", "source_id", "event_id"),)


class Quarantine(Scoped, Base):
    __tablename__ = "quarantine"
    inbox_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inbox.id"))
    event_id: Mapped[str]
    payload_hash: Mapped[str]
    payload: Mapped[dict[str, Any]]
    received_at: Mapped[datetime]
    __table_args__ = (UniqueConstraint("inbox_id", "payload_hash"),)


class Process(Scoped, Base):
    __tablename__ = "process_instances"
    process_key: Mapped[str]
    process_type: Mapped[str]
    business_status: Mapped[str]
    technical_status: Mapped[str]
    current_step: Mapped[str]
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"))
    interface_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interfaces.id"))
    sender_partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id"))
    receiver_partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id"))
    started_at: Mapped[datetime]
    last_event_at: Mapped[datetime]
    completed_at: Mapped[datetime | None]
    waiting_since: Mapped[datetime | None]
    source_retry_count: Mapped[int] = mapped_column(default=0)
    last_http_status: Mapped[int | None]
    last_error_code: Mapped[str | None]
    malo_id_known: Mapped[bool | None]
    needs_review: Mapped[bool] = mapped_column(default=False)
    # Sources that must be readable before a missing reply may be called missing.
    observed_by: Mapped[list[uuid.UUID]] = mapped_column(default=list, server_default="{}")
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (
        UniqueConstraint("workspace_id", "process_key"),
        Index("ix_process_list", "workspace_id", "last_event_at", "id"),
        Index("ix_process_status", "workspace_id", "business_status"),
    )


class ProcessStep(Scoped, Base):
    __tablename__ = "process_steps"
    process_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("process_instances.id"))
    operation_id: Mapped[str]
    step: Mapped[str]
    state: Mapped[str]
    attempts: Mapped[int]
    started_at: Mapped[datetime]
    last_event_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("process_id", "operation_id"),)


class Message(Scoped, Base):
    __tablename__ = "messages"
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"))
    message_id: Mapped[str]
    process_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("process_instances.id"))
    interface_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interfaces.id"))
    operation_id: Mapped[str | None]
    step: Mapped[str]
    sender_role: Mapped[str | None]
    receiver_role: Mapped[str | None]
    technical_status: Mapped[str]
    business_outcome: Mapped[str | None]
    http_status: Mapped[int | None]
    error_code: Mapped[str | None]
    attempt_no: Mapped[int | None]
    message_version: Mapped[int | None]
    first_observed_at: Mapped[datetime]
    last_observed_at: Mapped[datetime]
    observation_count: Mapped[int]
    needs_review: Mapped[bool] = mapped_column(default=False)
    last_follow_up_at: Mapped[datetime | None]  # last time an unfinished status was asked for again
    __table_args__ = (
        UniqueConstraint("workspace_id", "source_id", "message_id"),
        Index("ix_message_list", "workspace_id", "first_observed_at", "id"),
        Index("ix_message_status", "workspace_id", "technical_status"),
        Index("ix_message_process", "process_id"),
    )


class Observation(Scoped, Base):
    __tablename__ = "observations"
    inbox_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inbox.id"), unique=True)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"))
    interface_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interfaces.id"))
    event_id: Mapped[str]
    message_id: Mapped[str | None]
    operation_id: Mapped[str | None]
    correlation_id: Mapped[str | None]
    process_ref: Mapped[str | None]
    process_type: Mapped[str | None]
    step: Mapped[str]
    sender_role: Mapped[str | None]
    receiver_role: Mapped[str | None]
    sender_partner_key: Mapped[str | None]
    receiver_partner_key: Mapped[str | None]
    occurred_at: Mapped[datetime]
    received_at: Mapped[datetime]
    source_version: Mapped[int | None]
    message_version: Mapped[int | None]
    technical_status: Mapped[str]
    raw_status: Mapped[str | None]
    business_outcome: Mapped[str | None]
    http_status: Mapped[int | None]
    error_code: Mapped[str | None]
    error_text: Mapped[str | None]
    malo_id_present: Mapped[bool | None]
    melo_id_present: Mapped[bool | None]
    attempt_no: Mapped[int | None]
    process_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("process_instances.id"))
    link_state: Mapped[str]
    link_reason: Mapped[str | None]
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (
        Index("ix_obs_process", "process_id", "occurred_at"),
        Index("ix_obs_event", "workspace_id", "event_id"),
        Index("ix_obs_operation", "workspace_id", "operation_id"),
        Index("ix_obs_correlation", "workspace_id", "correlation_id"),
        Index("ix_obs_message", "workspace_id", "source_id", "message_id"),
        Index(
            "ix_obs_unlinked",
            "workspace_id",
            "occurred_at",
            postgresql_where=text("link_state <> 'LINKED'"),
        ),
        CheckConstraint("(link_state = 'LINKED') = (process_id IS NOT NULL)", name="ck_obs_link"),
    )


class Link(Scoped, Base):
    __tablename__ = "links"
    observation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("observations.id"), index=True)
    process_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("process_instances.id"))
    method: Mapped[str]  # PROCESS_ID | OPERATION_ID | CORRELATION_ID | MANUAL
    reason: Mapped[str | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime]


class PolicyVersion(Scoped, Base):
    __tablename__ = "policy_versions"
    version: Mapped[int]
    warn_after_seconds: Mapped[int]
    breach_after_seconds: Mapped[int]
    escalate_after_seconds: Mapped[int]
    valid_from: Mapped[datetime]
    note: Mapped[str]
    __table_args__ = (
        UniqueConstraint("workspace_id", "version"),
        CheckConstraint(
            "warn_after_seconds < breach_after_seconds AND breach_after_seconds < escalate_after_seconds",
            name="ck_policy_order",
        ),
    )


class Deadline(Scoped, Base):
    __tablename__ = "deadlines"
    process_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("process_instances.id"))
    policy_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("policy_versions.id"))
    operation_id: Mapped[str]
    step: Mapped[str]
    start_event_id: Mapped[str]
    started_at: Mapped[datetime]
    warn_at: Mapped[datetime]
    breach_at: Mapped[datetime]
    state: Mapped[str]
    breached_at: Mapped[datetime | None]
    reply_event_id: Mapped[str | None]
    resolved_at: Mapped[datetime | None]
    __table_args__ = (
        UniqueConstraint("process_id", "operation_id", "start_event_id"),
        Index("ix_deadline_due", "workspace_id", "state", "breach_at"),
    )


class Incident(Scoped, Base):
    __tablename__ = "incidents"
    incident_key: Mapped[str]
    aggregation_key: Mapped[str]
    episode_no: Mapped[int] = mapped_column(default=1)
    previous_incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id"))
    process_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("process_instances.id"))
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"))
    interface_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interfaces.id"))
    operation_id: Mapped[str | None]
    step: Mapped[str | None]
    rule_code: Mapped[str]
    rule_version: Mapped[str]
    category: Mapped[str]
    priority: Mapped[str]
    owner_team: Mapped[str]
    status: Mapped[str] = mapped_column(default="OPEN")
    title: Mapped[str]
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    occurrence_ids: Mapped[list[str]]
    evidence_ids: Mapped[list[str]]
    occurrence_count: Mapped[int]
    source_retry_count: Mapped[int] = mapped_column(default=0)
    first_occurrence_at: Mapped[datetime]
    last_occurrence_at: Mapped[datetime]
    correction_event_id: Mapped[str | None]
    recovered_at: Mapped[datetime | None]
    recovery_event_id: Mapped[str | None]
    recovery_note: Mapped[str | None]
    opened_at: Mapped[datetime]
    first_assigned_at: Mapped[datetime | None]
    first_resolved_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    resolution_kind: Mapped[str | None]
    resolution_text: Mapped[str | None]
    escalated: Mapped[bool] = mapped_column(default=False)
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (
        UniqueConstraint("workspace_id", "incident_key"),
        UniqueConstraint("workspace_id", "aggregation_key", "episode_no"),
        Index(
            "uq_incident_active_episode",
            "workspace_id",
            "aggregation_key",
            unique=True,
            postgresql_where=text("status IN ('OPEN','ACKNOWLEDGED','IN_PROGRESS')"),
        ),
        Index("ix_incident_list", "workspace_id", "status", "opened_at", "id"),
        Index("ix_incident_process", "process_id"),
    )


class IncidentAffected(Base):
    __tablename__ = "incident_affected"
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), primary_key=True)
    process_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("process_instances.id"), primary_key=True, index=True
    )


class IncidentEvent(Scoped, Base):
    __tablename__ = "incident_events"
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    kind: Mapped[str]
    from_status: Mapped[str | None]
    to_status: Mapped[str | None]
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    actor_label: Mapped[str]
    comment: Mapped[str | None]
    evidence_event_id: Mapped[str | None]
    at: Mapped[datetime]


class Assignment(Scoped, Base):
    __tablename__ = "assignments"
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    team: Mapped[str]
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    at: Mapped[datetime]


class OutboxMessage(Scoped, Base):
    __tablename__ = "outbox"
    dedupe_key: Mapped[str]
    payload: Mapped[dict[str, Any]]
    created_at: Mapped[datetime]
    dispatched_at: Mapped[datetime | None]
    __table_args__ = (
        UniqueConstraint("workspace_id", "dedupe_key"),
        Index("ix_outbox_pending", "created_at", postgresql_where=text("dispatched_at IS NULL")),
    )


class Notification(Scoped, Base):
    __tablename__ = "notifications"
    outbox_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("outbox.id"), unique=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    recipient_team: Mapped[str]
    kind: Mapped[str]  # PRIMARY | ESCALATION
    title: Mapped[str]
    created_at: Mapped[datetime]


class Job(Scoped, Base):
    __tablename__ = "jobs"
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    kind: Mapped[str]
    payload: Mapped[dict[str, Any]]
    status: Mapped[str] = mapped_column(default="PENDING")  # PENDING | LEASED | DONE | DEAD
    attempts: Mapped[int] = mapped_column(default=0)
    run_at: Mapped[datetime] = mapped_column(server_default=func.now())
    lease_owner: Mapped[str | None]
    lease_until: Mapped[datetime | None]
    last_error: Mapped[str | None]
    dedupe_key: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
    __table_args__ = (
        Index(
            "ix_jobs_due", "kind", "run_at", "seq", postgresql_where=text("status IN ('PENDING','LEASED')")
        ),
        Index(
            "uq_jobs_pending_dedupe",
            "workspace_id",
            "dedupe_key",
            unique=True,
            postgresql_where=text("status = 'PENDING' AND dedupe_key IS NOT NULL"),
        ),
    )


class Runbook(Id, Base):
    """Shared reference documents without customer data, therefore not scoped to a workspace."""

    __tablename__ = "runbooks"
    code: Mapped[str]
    version: Mapped[int]
    title: Mapped[str]
    symptom: Mapped[str]
    applies_when: Mapped[str]
    steps: Mapped[list[str]]
    recovery: Mapped[str]
    escalation: Mapped[str]
    rule_codes: Mapped[list[str]]
    valid_from: Mapped[datetime]
    embedding: Mapped[Any | None] = mapped_column(Vector(EMBEDDING_DIM))
    search: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('german', title), 'A') || "
            "setweight(to_tsvector('german', symptom), 'B') || "
            "to_tsvector('german', applies_when || ' ' || recovery || ' ' || escalation)",
            persisted=True,
        ),
    )
    __table_args__ = (
        UniqueConstraint("code", "version"),
        Index("ix_runbook_search", "search", postgresql_using="gin"),
    )


class HistoricalIncident(Scoped, Base):
    """De-identified archive for retrieval only. Never part of operational key figures."""

    __tablename__ = "historical_incidents"
    archive_key: Mapped[str]
    rule_code: Mapped[str]
    title: Mapped[str]
    summary: Mapped[str]
    solution: Mapped[str]
    closed_at: Mapped[datetime]
    embedding: Mapped[Any | None] = mapped_column(Vector(EMBEDDING_DIM))
    search: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('german', title), 'A') || "
            "to_tsvector('german', summary || ' ' || solution)",
            persisted=True,
        ),
    )
    __table_args__ = (
        UniqueConstraint("workspace_id", "archive_key"),
        Index("ix_archive_search", "search", postgresql_using="gin"),
    )


class Explanation(Scoped, Base):
    __tablename__ = "explanations"
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"), index=True)
    question: Mapped[str]
    mode: Mapped[str]  # rules | model
    provider: Mapped[str]
    model: Mapped[str | None]
    prompt_version: Mapped[str]
    output: Mapped[dict[str, Any]]
    source_ids: Mapped[list[str]]
    fallback_reason: Mapped[str | None]
    latency_ms: Mapped[int]
    tokens_in: Mapped[int | None]
    tokens_out: Mapped[int | None]
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime]


class Report(Scoped, Base):
    __tablename__ = "reports"
    report_key: Mapped[str]
    format: Mapped[str]
    filters: Mapped[dict[str, Any]]
    summary: Mapped[dict[str, Any]]
    team_scope: Mapped[str | None]
    as_of: Mapped[datetime]
    filename: Mapped[str]
    media_type: Mapped[str]
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    sha256: Mapped[str]
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime]
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (UniqueConstraint("workspace_id", "report_key"),)


class AuditEvent(Base):
    """Append-only: a trigger in the migration rejects UPDATE, DELETE and TRUNCATE."""

    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"))
    actor_id: Mapped[uuid.UUID | None]
    actor_label: Mapped[str]
    actor_type: Mapped[str]  # USER | SYSTEM | SOURCE
    action: Mapped[str]
    object_type: Mapped[str]
    object_id: Mapped[str]
    trace_id: Mapped[str]
    diff: Mapped[dict[str, Any]]
    at: Mapped[datetime]
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (
        Index("ix_audit_list", "workspace_id", "id"),
        Index("ix_audit_object", "workspace_id", "object_type", "object_id"),
    )


class StreamEvent(Base):
    __tablename__ = "stream_events"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id"))
    kind: Mapped[str]
    object_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (Index("ix_stream", "workspace_id", "id"),)


class IdempotencyKey(Scoped, Base):
    __tablename__ = "idempotency_keys"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    key: Mapped[str] = mapped_column(String(100))
    request_hash: Mapped[str]
    response: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (UniqueConstraint("workspace_id", "user_id", "key"),)


__all__ = [name for name, value in globals().items() if isinstance(value, type) and issubclass(value, Base)]
