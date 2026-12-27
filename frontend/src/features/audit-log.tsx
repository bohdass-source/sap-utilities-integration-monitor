"use client";

import { PageHeader, TextLink } from "@/components/ui";
import { List } from "@/features/list-page";
import type { Schemas } from "@/lib/api";
import { formatFull } from "@/lib/format";
import { auditActions } from "@/lib/labels";

type Item = Schemas["AuditItem"];

export function AuditLog() {
  return (
    <>
      <PageHeader
        title="Audit-Protokoll"
        intro="Wer hat wann was geändert. Einträge können über die Anwendung weder geändert noch gelöscht werden."
      />
      <List<Item>
        path="/audit"
        caption="Audit-Protokoll"
        fields={["period", "q"]}
        searchHint="Objekt oder Trace-ID (exakt), oder Name der Person"
        columns={[
          {
            header: "Zeitpunkt",
            cell: (row) => (
              <time dateTime={row.at} title={`Technisch erfasst ${formatFull(row.recorded_at)}`} className="tabular-nums">
                {formatFull(row.at)}
              </time>
            ),
          },
          { header: "Wer", cell: (row) => row.actor },
          { header: "Aktion", cell: (row) => auditActions[row.action] ?? row.action },
          { header: "Objekt", cell: (row) => <Subject item={row} /> },
          { header: "Änderung", cell: (row) => <Diff diff={row.diff} /> },
          { header: "Trace-ID", cell: (row) => <span className="font-mono text-xs">{row.trace_id === "-" ? "Keine" : row.trace_id}</span> },
        ]}
      />
    </>
  );
}

function Subject({ item }: { item: Item }) {
  const paths: Record<string, string> = { incident: "/stoerungen", process: "/prozesse" };
  const path = paths[item.object_type];
  return path ? (
    <TextLink href={`${path}/${item.object_id}`}>{item.object_id}</TextLink>
  ) : (
    <span className="break-all">{item.object_id}</span>
  );
}

function Diff({ diff }: { diff: Item["diff"] }) {
  const entries = Object.entries(diff);
  if (entries.length === 0) return <span className="text-muted">Keine Werte</span>;
  return (
    <details>
      <summary className="text-muted hover:text-ink">Werte anzeigen</summary>
      <pre className="mt-1 max-w-md overflow-x-auto rounded-md bg-raised p-2 text-xs whitespace-pre-wrap">
        {JSON.stringify(diff, null, 2)}
      </pre>
    </details>
  );
}
