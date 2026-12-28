import { Direction, Status } from "@/components/status";
import type { Column } from "@/components/table";
import { TextLink } from "@/components/ui";
import type { Schemas } from "@/lib/api";
import { formatDateTime, UNKNOWN } from "@/lib/format";
import { openAnswer } from "@/lib/labels";

const Mono = ({ children }: { children: React.ReactNode }) => (
  <span className="font-mono text-xs whitespace-nowrap">{children}</span>
);

export const When = ({ at }: { at: string | null | undefined }) =>
  at ? (
    <time dateTime={at} className="whitespace-nowrap tabular-nums">
      {formatDateTime(at)}
    </time>
  ) : (
    <span className="text-muted">Nie</span>
  );

export const incidentColumns: Column<Schemas["IncidentItem"]>[] = [
  {
    header: "Störung",
    cell: (row) => (
      <>
        <TextLink href={`/stoerungen/${row.incident_key}`}>{row.incident_key}</TextLink>
        <span className="block min-w-48">{row.title}</span>
      </>
    ),
  },
  { header: "Priorität", sort: "priority", cell: (row) => <Status kind="priority" code={row.priority} /> },
  { header: "Status", sort: "status", cell: (row) => <Status kind="incident" code={row.status} /> },
  {
    header: "Vorgang",
    cell: (row) =>
      row.process_id ? (
        <TextLink href={`/prozesse/${row.process_id}`} className="whitespace-nowrap">
          {row.process_id}
        </TextLink>
      ) : (
        <span className="whitespace-nowrap">Quelle {row.source}</span>
      ),
  },
  {
    header: "Zuständig",
    cell: (row) => (
      <>
        {row.owner_team}
        <span className="block text-xs text-muted">{row.assignee ?? "Nicht zugewiesen"}</span>
      </>
    ),
  },
  { header: "Eröffnet", sort: "opened_at", cell: (row) => <When at={row.opened_at} /> },
  {
    header: "Fehlversuche",
    align: "right",
    cell: (row) => row.occurrence_count,
  },
];

export const processColumns: Column<Schemas["ProcessItem"]>[] = [
  {
    header: "Vorgang",
    sort: "process_id",
    cell: (row) => (
      <>
        <TextLink href={`/prozesse/${row.process_id}`} className="whitespace-nowrap">
          {row.process_id}
        </TextLink>
        <span className="block text-xs text-muted">{row.process_type}</span>
      </>
    ),
  },
  { header: "Richtung", cell: (row) => <Direction from={row.sender_role} to={row.receiver_role} /> },
  { header: "Marktpartner", cell: (row) => row.partner ?? UNKNOWN },
  { header: "Technisch", cell: (row) => <Status kind="technical" code={row.technical_status} /> },
  {
    header: "Fachlich",
    sort: "business_status",
    cell: (row) => <Status kind="business" code={row.business_status} />,
  },
  { header: "Aktueller Schritt", cell: (row) => row.current_step_label },
  { header: "Letzte Meldung", sort: "last_event_at", cell: (row) => <When at={row.last_event_at} /> },
  {
    header: "Offene Störungen",
    align: "right",
    cell: (row) =>
      row.open_incidents > 0 ? (
        <TextLink href={`/stoerungen?q=${row.process_id}`}>{row.open_incidents}</TextLink>
      ) : (
        0
      ),
  },
];

export const messageColumns: Column<Schemas["MessageItem"]>[] = [
  {
    header: "Nachricht",
    sort: "message_id",
    cell: (row) => (
      <>
        <TextLink href={`/nachrichten/${row.id}`}>
          <Mono>{row.message_id}</Mono>
        </TextLink>
        <span className="block text-xs text-muted">{row.step_label}</span>
      </>
    ),
  },
  { header: "Richtung", cell: (row) => <Direction from={row.sender_role} to={row.receiver_role} /> },
  {
    header: "Technisch",
    sort: "technical_status",
    cell: (row) => <Status kind="technical" code={row.technical_status} />,
  },
  { header: "HTTP", align: "right", cell: (row) => row.http_status ?? UNKNOWN },
  { header: "Fachliches Ergebnis", cell: (row) => <Status kind="outcome" code={row.business_outcome} /> },
  { header: "Versuch", align: "right", cell: (row) => row.attempt_no ?? UNKNOWN },
  {
    header: "Vorgang",
    cell: (row) =>
      row.process_id ? (
        <TextLink href={`/prozesse/${row.process_id}`} className="whitespace-nowrap">
          {row.process_id}
        </TextLink>
      ) : (
        "Nicht zugeordnet"
      ),
  },
  { header: "Schnittstelle", cell: (row) => <Mono>{row.interface ?? UNKNOWN}</Mono> },
  { header: "Beobachtet", sort: "first_observed_at", cell: (row) => <When at={row.first_observed_at} /> },
];

export const deadlineColumns: Column<Schemas["DeadlineItem"]>[] = [
  {
    header: "Vorgang",
    cell: (row) => (
      <>
        <TextLink href={`/prozesse/${row.process_id}?ansicht=fristen`} className="whitespace-nowrap">
          {row.process_id}
        </TextLink>
        <span className="block text-xs text-muted">{row.process_type}</span>
      </>
    ),
  },
  {
    header: "Erwartete Antwort auf",
    cell: (row) => (
      <>
        {row.step_label}
        <span className="block text-xs text-muted">{row.partner ?? UNKNOWN}</span>
      </>
    ),
  },
  { header: "Status", sort: "state", cell: (row) => <Status kind="deadline" code={row.state} /> },
  { header: "Beginn", sort: "started_at", cell: (row) => <When at={row.started_at} /> },
  { header: "Frist endet", sort: "breach_at", cell: (row) => <When at={row.breach_at} /> },
  {
    header: "Antwort",
    cell: (row) =>
      row.resolved_at ? <When at={row.resolved_at} /> : <span className="text-muted">{openAnswer(row.state)}</span>,
  },
  { header: "Quelle", cell: (row) => <Status kind="freshness" code={row.freshness} /> },
];
