/** German wording and appearance for every code of the API. Unknown codes are shown unchanged. */

export type Tone = "critical" | "warning" | "ok" | "info" | "neutral";
export type IconName =
  | "check"
  | "x"
  | "warning"
  | "clock"
  | "repeat"
  | "question"
  | "circle"
  | "progress"
  | "pause"
  | "prohibit"
  | "up"
  | "down"
  | "minus"
  | "lock"
  | "eye";

export interface Label {
  text: string;
  tone: Tone;
  icon: IconName;
}

type Labels = Record<string, Label>;
const label = (text: string, tone: Tone, icon: IconName): Label => ({ text, tone, icon });

export const technicalStatus: Labels = {
  PROCESSING: label("In Verarbeitung", "info", "progress"),
  COMPLETED: label("Technisch zugestellt", "ok", "check"),
  RETRY: label("Quelle wiederholt", "warning", "repeat"),
  FAILED: label("Fehlgeschlagen", "critical", "x"),
  ESCALATED: label("Eskaliert", "critical", "up"),
  ABANDONED: label("Abgebrochen, Ergebnis offen", "warning", "question"),
  CANCELLED: label("Storniert", "neutral", "prohibit"),
  DISCARDED: label("Verworfen", "neutral", "prohibit"),
  UNKNOWN: label("Unbekannt", "neutral", "question"),
};

export const businessStatus: Labels = {
  NEW: label("Neu", "neutral", "circle"),
  WAITING_FOR_REPLY: label("Wartet auf Antwort", "info", "clock"),
  IN_PROGRESS: label("In Bearbeitung", "info", "progress"),
  BLOCKED: label("Blockiert", "critical", "prohibit"),
  REJECTED: label("Fachlich abgelehnt", "warning", "x"),
  COMPLETED: label("Abgeschlossen", "ok", "check"),
  UNKNOWN: label("Unbekannt", "neutral", "question"),
};

export const businessOutcome: Labels = {
  IDENTIFIED: label("MaLo-ID ermittelt", "ok", "check"),
  AMBIGUOUS: label("Nicht eindeutig", "warning", "question"),
  NOT_FOUND: label("Nicht gefunden", "warning", "x"),
  ACCEPTED: label("Fachlich bestätigt", "ok", "check"),
  REJECTED: label("Fachlich abgelehnt", "warning", "x"),
  VALIDATION_REJECTED: label("Prüfung abgelehnt", "critical", "x"),
  PROCESSED: label("Verarbeitet", "ok", "check"),
  PROCESSING_ERROR: label("Verarbeitung fehlgeschlagen", "critical", "x"),
  UNKNOWN: label("Unbekannt", "neutral", "question"),
};

export const incidentStatus: Labels = {
  OPEN: label("Offen", "critical", "circle"),
  ACKNOWLEDGED: label("Angenommen", "warning", "eye"),
  IN_PROGRESS: label("In Bearbeitung", "info", "progress"),
  RESOLVED: label("Gelöst", "ok", "check"),
  CLOSED: label("Geschlossen", "neutral", "lock"),
};

export const priority: Labels = {
  KRITISCH: label("Kritisch", "critical", "warning"),
  HOCH: label("Hoch", "critical", "up"),
  MITTEL: label("Mittel", "warning", "minus"),
  NIEDRIG: label("Niedrig", "neutral", "down"),
};

export const deadlineState: Labels = {
  RUNNING: label("Läuft", "info", "clock"),
  WARNING: label("Warnung", "warning", "warning"),
  BREACHED: label("Überfällig", "critical", "x"),
  MET: label("Eingehalten", "ok", "check"),
  MET_LATE: label("Verspätet erfüllt", "warning", "check"),
  OBSERVATION_GAP: label("Nicht beobachtbar", "neutral", "question"),
  CANCELLED: label("Entfallen", "neutral", "prohibit"),
};

export const freshness: Labels = {
  FRESH: label("Aktuell", "ok", "check"),
  STALE: label("Veraltet", "warning", "clock"),
  PAUSED: label("Lesen angehalten", "critical", "pause"),
  NOT_CONFIGURED: label("Nicht konfiguriert", "neutral", "prohibit"),
  NO_DATA: label("Keine Daten", "neutral", "question"),
};

export const linkState: Labels = {
  LINKED: label("Zugeordnet", "ok", "check"),
  PENDING: label("Wartet auf Bezug", "info", "clock"),
  AMBIGUOUS: label("Nicht eindeutig", "warning", "question"),
};

export const readOutcome: Labels = {
  OK: label("Gelesen", "ok", "check"),
  RETRYABLE: label("Vorübergehend gestört", "warning", "repeat"),
  REJECTED: label("Abgelehnt", "critical", "x"),
};

export function lookup(labels: Labels, code: string | null | undefined): Label {
  return labels[code ?? "UNKNOWN"] ?? label(code ?? "Unbekannt", "neutral", "question");
}

/** Contract fields that may differ between two versions of one event. */
export const fieldNames: Record<string, string> = {
  malo_id_present: "MaLo-ID",
  melo_id_present: "MeLo-ID",
  business_outcome: "Fachliches Ergebnis",
  technical_status: "Technischer Status",
  occurred_at: "Zeitpunkt",
  http_status: "HTTP-Status",
  error_code: "Fehlercode",
  attempt_no: "Versuch der Quelle",
  message_id: "Nachricht",
  message_version: "Fassung der Nachricht",
  process_id: "Vorgang",
  correlation_id: "Korrelation",
  step_code: "Schritt",
};

export function fieldValue(field: string, value: unknown): string {
  if (value === null || value === undefined) return "leer";
  if (typeof value === "boolean") return value ? "vorhanden" : "fehlt";
  const text = String(value);
  if (field === "business_outcome") return lookup(businessOutcome, text).text;
  if (field === "technical_status") return lookup(technicalStatus, text).text;
  return text;
}

export const roles: Record<string, string> = {
  ADMIN: "Administration",
  SAP_CONSULTANT: "SAP-Beratung",
  IT_SUPPORT: "IT-Support",
  FACHBEREICH: "Fachbereich",
  AUDITOR: "Revision",
};

export const marketRoles: Record<string, string> = {
  LF: "Lieferant (LF)",
  NB: "Netzbetreiber (NB)",
  MSB: "Messstellenbetreiber (MSB)",
  ERP: "Abrechnungssystem (ERP)",
};

export const incidentEvents: Record<string, string> = {
  OPENED: "Störung eröffnet",
  ASSIGNED: "Zugewiesen",
  STATUS_CHANGED: "Status geändert",
  COMMENT: "Kommentar",
  BUSINESS_CONFIRMED: "Fachliches Ergebnis bestätigt",
  CORRECTION_OBSERVED: "Korrigierter Eingang beobachtet",
  RECOVERY_OBSERVED: "Wiederherstellung belegt",
  RECOVERY_LOST: "Wiederherstellung widerlegt",
  FINDING_REVISED: "Feststellung überprüft",
  ESCALATED: "Eskaliert",
  OPERATION_ASSIGNED: "Schritt zugeordnet",
  OCCURRENCES_MOVED: "Vorkommen einem anderen Schritt zugeordnet",
};

export const resolutionKinds: Record<string, string> = {
  FIXED: "Behoben",
  FALSE_ALARM: "Fehlalarm",
  CLOSED_WITHOUT_RECOVERY: "Ohne belegte Wiederherstellung geschlossen",
};

export const auditActions: Record<string, string> = {
  "deadline.breach_revised": "Fristverletzung überprüft",
  "demo.scenario_advanced": "Simulation fortgesetzt",
  "incident.assigned": "Störung zugewiesen",
  "incident.business_confirmed": "Fachliches Ergebnis bestätigt",
  "incident.commented": "Störung kommentiert",
  "incident.finding_revised": "Feststellung überprüft",
  "incident.opened": "Störung eröffnet",
  "incident.transitioned": "Störungsstatus geändert",
  "observation.link_withdrawn": "Zuordnung zurückgenommen",
  "observation.linked": "Meldung zugeordnet",
  "policy.created": "Fristenregel angelegt",
  "report.created": "Bericht erstellt",
  "session.opened": "Angemeldet",
  "source.created": "Quelle angelegt",
  "source.rejected_acknowledged": "Nicht lesbare Einträge geprüft",
  "source.reread_requested": "Erneut geprüft",
  "source.token_rotated": "Dienstschlüssel erneuert",
  "user.changed": "Benutzer geändert",
  "user.created": "Benutzer angelegt",
};

/** What is known about an answer that has not been observed. */
export const openAnswer = (state: string): string =>
  ({ BREACHED: "Fehlt", RUNNING: "Steht aus", WARNING: "Steht aus", CANCELLED: "Entfallen" })[state] ?? "Unbekannt";
