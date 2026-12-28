"""Request and response models. They define the OpenAPI contract the typed web client is generated from."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.ai.contract import ExplanationOut
from app.domain.enums import IncidentStatus, ResolutionKind, Role, Team

Version = Annotated[int, Field(ge=1)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*")
    @classmethod
    def _storable(cls, value: Any) -> Any:
        if isinstance(value, str) and "\x00" in value:  # PostgreSQL cannot store it
            raise ValueError("NUL characters are not allowed")
        return value


class ErrorDetail(BaseModel):
    code: str
    message_de: str
    trace_id: str
    details: dict[str, Any] = {}


class ErrorOut(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "error": {
                        "code": "VERSION_CONFLICT",
                        "message_de": "Die Störung wurde zwischenzeitlich geändert.",
                        "trace_id": "0f8b7c1e5a2d4f60",
                        "details": {},
                    }
                }
            ]
        }
    )

    error: ErrorDetail


# --- session --------------------------------------------------------------------------------------


class LoginIn(Body):
    username: Annotated[str, Field(min_length=1, max_length=80)]
    password: Annotated[str, Field(min_length=1, max_length=200)]
    workspace: Annotated[str, Field(max_length=80)] | None = None


class WorkspaceIn(Body):
    workspace: Annotated[str, Field(min_length=1, max_length=80)]


class WorkspaceRef(BaseModel):
    key: str
    name: str
    profile: str | None


class LoginOptions(BaseModel):
    demo: bool


class MeOut(BaseModel):
    user_id: uuid.UUID
    username: str
    display_name: str
    role: Role
    team: str | None
    csrf_token: str
    workspace: WorkspaceRef
    workspaces: list[WorkspaceRef]
    simulation: bool
    clock_mode: str
    now: datetime


class OkOut(BaseModel):
    ok: bool = True


# --- monitoring -----------------------------------------------------------------------------------


class Ref(BaseModel):
    key: str
    name: str


class Page(BaseModel):
    total: int
    page: int
    page_size: int
    as_of: datetime


class ProcessItem(BaseModel):
    id: uuid.UUID
    process_id: str
    process_type: str
    business_status: str
    technical_status: str
    current_step: str
    current_step_label: str
    sender_role: str | None
    receiver_role: str | None
    supplier: str | None
    partner: str | None
    interface: str | None
    source: str
    started_at: datetime
    last_event_at: datetime
    waiting_since: datetime | None
    source_retry_count: int
    open_incidents: int


class ProcessPage(Page):
    items: list[ProcessItem]


class MessageItem(BaseModel):
    id: uuid.UUID
    message_id: str
    process_id: str | None
    operation_id: str | None
    step: str
    step_label: str
    sender_role: str | None
    receiver_role: str | None
    interface: str | None
    source: str
    technical_status: str
    business_outcome: str | None
    http_status: int | None
    error_code: str | None
    attempt_no: int | None
    message_version: int | None
    observation_count: int
    needs_review: bool
    first_observed_at: datetime
    last_observed_at: datetime


class MessagePage(Page):
    items: list[MessageItem]


class ObservationOut(BaseModel):
    id: uuid.UUID
    event_id: str
    message_id: str | None
    operation_id: str | None
    correlation_id: str | None
    process_ref: str | None
    step: str
    step_label: str
    sender_role: str | None
    receiver_role: str | None
    source: str
    interface: str | None
    occurred_at: datetime
    received_at: datetime
    technical_status: str
    raw_status: str | None
    business_outcome: str | None
    http_status: int | None
    error_code: str | None
    error: str | None
    malo_id_present: bool | None
    melo_id_present: bool | None
    attempt_no: int | None
    message_version: int | None
    redelivery_count: int
    link_state: str
    link_reason: str | None
    link_method: str | None
    version: int


class MessageDetail(BaseModel):
    message: MessageItem
    observations: list[ObservationOut]


class StepOut(BaseModel):
    operation_id: str
    step: str
    step_label: str
    state: str
    attempts: int
    started_at: datetime
    ended_at: datetime | None


class DeadlineItem(BaseModel):
    id: uuid.UUID
    process_id: str
    process_type: str
    operation_id: str
    step: str
    step_label: str
    interface: str | None
    partner: str | None
    state: str
    started_at: datetime
    warn_at: datetime
    breach_at: datetime
    breached_at: datetime | None
    resolved_at: datetime | None
    policy_version: int
    freshness: str


class DeadlinePage(Page):
    items: list[DeadlineItem]


class IncidentItem(BaseModel):
    id: uuid.UUID
    incident_key: str
    episode_no: int
    process_id: str | None
    process_type: str | None
    source: str
    interface: str | None
    rule_code: str
    category: str
    priority: str
    owner_team: str
    assignee: str | None
    status: str
    title: str
    occurrence_count: int
    source_retry_count: int
    affected_count: int
    assignee_id: uuid.UUID | None
    opened_at: datetime
    last_occurrence_at: datetime
    recovered_at: datetime | None
    escalated: bool
    version: int


class IncidentPage(Page):
    items: list[IncidentItem]


class ProcessDetail(BaseModel):
    process: ProcessItem
    last_http_status: int | None
    last_error_code: str | None
    last_error: str | None
    malo_id_known: bool | None
    needs_review: bool
    completed_at: datetime | None
    monitor_send_count: Literal[0] = 0
    steps: list[StepOut]
    deadlines: list[DeadlineItem]
    incidents: list[IncidentItem]
    source_incidents: list[IncidentItem]
    demo_release: "ReleaseOut | None" = None


class TimelineOut(BaseModel):
    items: list[ObservationOut]


class IncidentEventOut(BaseModel):
    kind: str
    from_status: str | None
    to_status: str | None
    actor: str
    comment: str | None
    evidence_event_id: str | None
    at: datetime


class PersonRef(BaseModel):
    id: uuid.UUID
    name: str
    role: str
    team: str | None


class RunbookRef(BaseModel):
    code: str
    version: int
    title: str


class NotificationOut(BaseModel):
    id: uuid.UUID
    incident_key: str
    recipient_team: str
    kind: str
    title: str
    created_at: datetime


class IncidentDetail(BaseModel):
    incident: IncidentItem
    rule_version: str
    finding_de: str
    hypothesis_de: str | None
    actions_de: list[str]
    retry_text_de: str
    evidence_ids: list[str]
    occurrence_ids: list[str]
    correction_event_id: str | None
    recovery_event_id: str | None
    recovery_note: str | None
    resolution_kind: str | None
    resolution_text: str | None
    first_assigned_at: datetime | None
    first_resolved_at: datetime | None
    ended_at: datetime | None
    runbook: RunbookRef | None
    episodes: list[Ref]
    affected: list[Ref]
    events: list[IncidentEventOut]
    notifications: list[NotificationOut]
    allowed_transitions: list[str]
    can_assign: bool
    can_comment: bool
    can_confirm_business: bool
    can_explain: bool
    questions: list[str]
    assignees: list[PersonRef]
    quarantine: list["QuarantineOut"]


class NotificationPage(Page):
    items: list[NotificationOut]


class AttemptOut(BaseModel):
    run_id: uuid.UUID
    attempt_no: int
    outcome: str
    http_status: int | None
    items: int
    at: datetime


class InterfaceItem(BaseModel):
    id: uuid.UUID
    interface_id: str
    name: str
    sender_role: str | None
    receiver_role: str | None
    source: str
    source_name: str
    system_kind: str
    freshness: str
    last_success_at: datetime | None
    last_attempt_at: datetime | None
    last_error_code: str | None
    last_http_status: int | None
    message_count: int
    failed_count: int
    capabilities_note: str


class ConnectorState(BaseModel):
    name: str
    configured: bool
    note_de: str


class RejectedOut(BaseModel):
    """An entry that was read but could not be interpreted. Its content is not stored."""

    id: uuid.UUID
    source: str
    reference: str
    error: str
    occurred_at: datetime | None  # not known if nothing before it could be read
    recorded_at: datetime


class InterfaceList(BaseModel):
    items: list[InterfaceItem]
    connectors: list[ConnectorState]
    rejected: list[RejectedOut]
    rejected_total: int
    dead_jobs: int
    pending_jobs: int
    as_of: datetime


class InterfaceDetail(BaseModel):
    interface: InterfaceItem
    checkpoint_position: int | None
    checkpoint_at: datetime | None
    attempts: list[AttemptOut]


class UnlinkedPage(Page):
    items: list[ObservationOut]


class QuarantineOut(BaseModel):
    id: uuid.UUID
    event_id: str
    source: str
    received_at: datetime
    differences: list["FieldDifference"]


class FieldDifference(BaseModel):
    field: str
    first: Any
    second: Any


class DurationFigure(BaseModel):
    median_seconds: float | None
    p95_seconds: float | None
    sample_size: int
    open_intervals: int


class TechnicalFailure(BaseModel):
    failed: int
    completed: int
    rate: float | None
    outside_denominator: dict[str, int]


class Figures(BaseModel):
    active_incidents: int
    critical_incidents: int
    overdue_waits: int
    violated_deadlines: int
    technical_failure: TechnicalFailure
    processes: dict[str, int]
    redeliveries: int
    time_to_assign: DurationFigure
    time_to_resolve: DurationFigure


class SeriesPoint(BaseModel):
    at: datetime
    messages: int
    failed: int


class Series(BaseModel):
    unit: str
    points: list[SeriesPoint]


class SourceState(BaseModel):
    source: str
    name: str
    freshness: str
    last_success_at: datetime | None
    last_error_code: str | None


class OverviewOut(BaseModel):
    as_of: datetime
    figures: Figures
    series: Series
    sources: list[SourceState]
    queue: list[IncidentItem]


class CauseRow(BaseModel):
    code: str
    title: str
    category: str
    owner_team: str
    active: int
    total: int
    occurrences: int


class InterfaceRow(BaseModel):
    interface_id: str
    name: str
    messages: int
    failed: int
    completed: int
    rate: float | None


class AnalysisOut(BaseModel):
    as_of: datetime
    causes: list[CauseRow]
    interfaces: list[InterfaceRow]


class MetaOut(BaseModel):
    sources: list[Ref]
    interfaces: list[Ref]
    partners: list[Ref]
    teams: list[str]
    process_types: list[str]
    rules: list[Ref]


# --- commands -------------------------------------------------------------------------------------


class LinkIn(Body):
    process_id: Annotated[str, Field(min_length=1, max_length=120)]
    reason: Annotated[str, Field(min_length=10, max_length=500)]
    expected_version: Version


class AcknowledgeIn(Body):
    reason: Annotated[str, Field(min_length=10, max_length=500)]


class AdvanceIn(Body):
    expected_step: Annotated[int, Field(ge=1)]


class AssignIn(Body):
    team: Team
    assignee_id: uuid.UUID | None = None
    expected_version: Version


class TransitionIn(Body):
    target: IncidentStatus
    reason: Annotated[str, Field(max_length=1000)] | None = None
    resolution_kind: ResolutionKind | None = None
    expected_version: Version


class CommentIn(Body):
    text: Annotated[str, Field(min_length=2, max_length=1000)]
    business_confirmation: bool = False
    expected_version: Version


class ExplainIn(Body):
    question: Annotated[str, Field(min_length=3, max_length=300)]
    use_model: bool = False


class CommandOut(BaseModel):
    id: str
    version: int | None = None


class HitOut(BaseModel):
    kind: str
    id: str
    title: str
    excerpt: str
    version: int | None
    score: float


class ExplainOut(BaseModel):
    id: uuid.UUID
    label_de: str
    question: str
    answer_de: str
    explanation: ExplanationOut
    cause_label_de: str
    missing_evidence_de: list[str]
    retry_text_de: str
    sources: list[HitOut]
    similar: list[HitOut]
    provider: str
    model: str | None
    prompt_version: str
    fallback_reason: str | None
    latency_ms: int
    tokens_in: int | None
    tokens_out: int | None
    created_at: datetime


class AssistantStatus(BaseModel):
    questions: list[str]
    provider: str
    model_available: bool
    external: bool
    semantic_search: bool


class RunbookOut(BaseModel):
    code: str
    version: int
    title: str
    symptom: str
    applies_when: str
    steps: list[str]
    recovery: str
    escalation: str
    rule_codes: list[str]
    valid_from: datetime


class SearchOut(BaseModel):
    mode: str
    hits: list[HitOut]


class ReportIn(Body):
    format: Literal["csv", "pdf", "xlsx"]
    filters: dict[str, Any] = {}


class ReportOut(BaseModel):
    id: uuid.UUID
    report_id: str
    format: str
    filename: str
    filters: dict[str, Any]
    summary: dict[str, Any]
    as_of: datetime
    created_at: datetime
    created_by: str
    team_scope: str | None
    sha256: str


class ReportPage(Page):
    items: list[ReportOut]


class AuditItem(BaseModel):
    id: int
    at: datetime
    recorded_at: datetime
    actor: str
    actor_type: str
    action: str
    object_type: str
    object_id: str
    trace_id: str
    diff: dict[str, Any]


class AuditPage(Page):
    items: list[AuditItem]


class UserOut(BaseModel):
    id: uuid.UUID
    username: str
    display_name: str
    role: Role
    team: str | None
    is_active: bool
    version: int


class UserList(BaseModel):
    items: list[UserOut]


class UserIn(Body):
    username: Annotated[str, Field(min_length=3, max_length=60, pattern=r"^[a-z0-9._-]+$")]
    display_name: Annotated[str, Field(min_length=2, max_length=100)]
    password: Annotated[str, Field(min_length=12, max_length=200)]
    role: Role
    team: Team | None = None


class UserPatch(Body):
    role: Role
    team: Team | None = None
    is_active: bool
    expected_version: Version


class PolicyOut(BaseModel):
    version: int
    warn_after_seconds: int
    breach_after_seconds: int
    escalate_after_seconds: int
    valid_from: datetime
    note: str


class PolicyList(BaseModel):
    items: list[PolicyOut]


class PolicyIn(Body):
    warn_after_seconds: Annotated[int, Field(ge=60, le=86_400 * 30)]
    breach_after_seconds: Annotated[int, Field(ge=60, le=86_400 * 30)]
    escalate_after_seconds: Annotated[int, Field(ge=60, le=86_400 * 60)]
    note: Annotated[str, Field(min_length=10, max_length=300)]


class ReleaseOut(BaseModel):
    scenario: str
    step: int
    label_de: str
    process_id: str
    clock: AwareDatetime


class ScenarioList(BaseModel):
    items: list[ReleaseOut]


class IngestOut(BaseModel):
    result: Literal["ACCEPTED", "DUPLICATE"]
    event_id: str


ProcessDetail.model_rebuild()
IncidentDetail.model_rebuild()
QuarantineOut.model_rebuild()
