"use client";

import { PageHeader, TextLink } from "@/components/ui";
import type { Column } from "@/components/table";
import { deadlineColumns, incidentColumns, messageColumns, processColumns, When } from "@/features/columns";
import { List, useRememberList } from "@/features/list-page";
import { type Schemas, useApi } from "@/lib/api";
import { formatDuration } from "@/lib/format";

export function IncidentList() {
  useRememberList("/stoerungen");
  return (
    <>
      <PageHeader title="Störungsmanagement" intro="Störungen annehmen, zuweisen, lösen und schließen." />
      <List<Schemas["IncidentItem"]>
        path="/incidents"
        caption="Störungen"
        fields={["incident_status", "priority", "code", "team", "process_type", "source", "period", "q"]}
        searchHint="Suche nach Störung oder Vorgang (exakte ID)"
        columns={incidentColumns}
        defaultSort="priority"
      />
    </>
  );
}

export function ProcessList() {
  useRememberList("/prozesse");
  return (
    <>
      <PageHeader
        title="Prozessmonitor"
        intro="Jeder Vorgang mit seinem technischen und seinem fachlichen Zustand. Beide werden getrennt bewertet."
      />
      <List<Schemas["ProcessItem"]>
        path="/processes"
        caption="Vorgänge"
        fields={["business_status", "process_type", "partner", "interface", "source", "team", "period", "q"]}
        searchHint="Suche nach Vorgang, Nachricht, Ereignis oder Korrelation (exakte ID)"
        columns={processColumns}
        defaultSort="last_event_at"
      />
    </>
  );
}

export function MessageList() {
  useRememberList("/nachrichten");
  return (
    <>
      <PageHeader
        title="Nachrichtenmonitor"
        intro="Technische Nachrichten mit ihrem letzten bekannten Stand. Inhalte und Marktlokationsnummern werden nicht gespeichert."
      />
      <List<Schemas["MessageItem"]>
        path="/messages"
        caption="Nachrichten"
        fields={["technical_status", "interface", "source", "sender", "receiver", "process_type", "period", "q"]}
        searchHint="Suche nach Nachricht, Ereignis, Operation oder Vorgang (exakte ID)"
        columns={messageColumns}
        defaultSort="first_observed_at"
      />
    </>
  );
}

export function DeadlineList() {
  const { data } = useApi<Schemas["PolicyList"]>("/policies");
  const policy = data?.items[0];
  return (
    <>
      <PageHeader
        title="Fristen & SLA"
        intro={
          policy
            ? `Interne Regel, Version ${policy.version}: Warnung nach ${formatDuration(policy.warn_after_seconds)}, Verletzung nach ${formatDuration(policy.breach_after_seconds)}, Eskalation nach ${formatDuration(policy.escalate_after_seconds)} (keine gesetzlichen Fristen)`
            : "Interne Wartezeiten auf fachliche Antworten. Das sind keine gesetzlichen Fristen."
        }
      />
      <List<Schemas["DeadlineItem"]>
        path="/deadlines"
        caption="Fristen"
        fields={["deadline_status", "process_type", "partner", "interface", "source", "team", "period", "q"]}
        searchHint="Suche nach Vorgang (exakte ID)"
        columns={deadlineColumns}
        defaultSort="breach_at"
      />
    </>
  );
}

const notificationColumns: Column<Schemas["NotificationOut"]>[] = [
  {
    header: "Mitteilung",
    cell: (row) => <TextLink href={`/stoerungen/${row.incident_key}`}>{row.title}</TextLink>,
  },
  { header: "Anlass", cell: (row) => (row.kind === "PRIMARY" ? "Neue Störung" : "Eskalation") },
  { header: "Team", cell: (row) => row.recipient_team },
  { header: "Zeitpunkt", cell: (row) => <When at={row.created_at} /> },
];

export function Notifications() {
  return (
    <>
      <PageHeader
        title="Mitteilungen"
        intro="Interne Mitteilungen an die Teams. Es werden keine E-Mails oder Nachrichten nach außen gesendet."
      />
      <List<Schemas["NotificationOut"]>
        path="/notifications"
        caption="Mitteilungen"
        columns={notificationColumns}
      />
    </>
  );
}
