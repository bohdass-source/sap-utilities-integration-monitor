"""Closed vocabularies. The three status layers are deliberately independent of each other."""

from enum import StrEnum


class TechnicalStatus(StrEnum):
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    RETRY = "RETRY"
    FAILED = "FAILED"
    ESCALATED = "ESCALATED"
    ABANDONED = "ABANDONED"
    CANCELLED = "CANCELLED"
    DISCARDED = "DISCARDED"
    UNKNOWN = "UNKNOWN"


class BusinessOutcome(StrEnum):
    IDENTIFIED = "IDENTIFIED"
    AMBIGUOUS = "AMBIGUOUS"
    NOT_FOUND = "NOT_FOUND"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    VALIDATION_REJECTED = "VALIDATION_REJECTED"
    PROCESSED = "PROCESSED"
    PROCESSING_ERROR = "PROCESSING_ERROR"
    UNKNOWN = "UNKNOWN"


class ProcessType(StrEnum):
    MALO_IDENT = "MaLo-ID-Ermittlung"
    SUPPLIER_SWITCH = "Lieferantenwechsel"
    METER_DATA = "Messwertübermittlung"
    MASTER_DATA = "Stammdatenänderung"


class BusinessStatus(StrEnum):
    NEW = "NEW"
    WAITING_FOR_REPLY = "WAITING_FOR_REPLY"
    IN_PROGRESS = "IN_PROGRESS"
    BLOCKED = "BLOCKED"
    REJECTED = "REJECTED"
    COMPLETED = "COMPLETED"
    UNKNOWN = "UNKNOWN"


class IncidentStatus(StrEnum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


ACTIVE_INCIDENT_STATUSES = (
    IncidentStatus.OPEN,
    IncidentStatus.ACKNOWLEDGED,
    IncidentStatus.IN_PROGRESS,
)


class ResolutionKind(StrEnum):
    FIXED = "FIXED"
    FALSE_ALARM = "FALSE_ALARM"
    CLOSED_WITHOUT_RECOVERY = "CLOSED_WITHOUT_RECOVERY"


class DeadlineState(StrEnum):
    RUNNING = "RUNNING"
    WARNING = "WARNING"
    BREACHED = "BREACHED"
    MET = "MET"
    MET_LATE = "MET_LATE"
    OBSERVATION_GAP = "OBSERVATION_GAP"
    CANCELLED = "CANCELLED"


class LinkState(StrEnum):
    LINKED = "LINKED"
    PENDING = "PENDING"
    AMBIGUOUS = "AMBIGUOUS"


class MarketRole(StrEnum):
    LF = "LF"
    NB = "NB"
    MSB = "MSB"
    ERP = "ERP"


class Role(StrEnum):
    ADMIN = "ADMIN"
    SAP_CONSULTANT = "SAP_CONSULTANT"
    IT_SUPPORT = "IT_SUPPORT"
    FACHBEREICH = "FACHBEREICH"
    AUDITOR = "AUDITOR"


class CollectionState(StrEnum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    NOT_CONFIGURED = "NOT_CONFIGURED"


class Priority(StrEnum):
    CRITICAL = "KRITISCH"
    HIGH = "HOCH"
    MEDIUM = "MITTEL"
    LOW = "NIEDRIG"


PRIORITY_RANK = {Priority.CRITICAL: 0, Priority.HIGH: 1, Priority.MEDIUM: 2, Priority.LOW: 3}


class Team(StrEnum):
    MARKTKOMMUNIKATION = "Marktkommunikation"
    PROZESSMANAGEMENT = "Prozessmanagement"
    IT_BETRIEB = "IT-Betrieb"
    INTEGRATIONSTEAM = "Integrationsteam"
    DATENMANAGEMENT = "Datenmanagement"
    IT_SUPPORT = "IT-Support"
