"use client";

import { DownloadSimpleIcon } from "@phosphor-icons/react";

import { buttonClass } from "@/components/button-class";
import { FilterBar } from "@/components/filters";
import { Button, Card, Empty, ErrorNotice, PageHeader } from "@/components/ui";
import { When } from "@/features/columns";
import { List } from "@/features/list-page";
import { apiUrl, type Schemas, useApi } from "@/lib/api";
import { useCommand } from "@/lib/command";
import { filterLink, filterQuery } from "@/lib/filter-query";
import { countOf, formatDateTime, formatNumber } from "@/lib/format";
import { incidentStatus, lookup, priority } from "@/lib/labels";
import { useSession } from "@/lib/session";
import { useUrlState } from "@/lib/url-state";

type Report = Schemas["ReportOut"];

const NAMES: Record<string, string> = {
  from: "ab",
  to: "bis",
  source: "Quelle",
  interface: "Schnittstelle",
  team: "Team",
  process_type: "Prozess",
  partner: "Marktpartner",
  status: "Status",
  priority: "Priorität",
  code: "Fehlerart",
  q: "Suche",
};

function describe(filters: Report["filters"]): string {
  const parts = Object.entries(filters).map(([key, raw]) => {
    const value = String(raw);
    if (key === "from" || key === "to") return `${NAMES[key]} ${formatDateTime(value)}`;
    if (key === "status") return `Status ${value === "ACTIVE" ? "alle aktiven" : lookup(incidentStatus, value).text}`;
    if (key === "priority") return `Priorität ${lookup(priority, value).text}`;
    return `${NAMES[key] ?? key} ${value}`;
  });
  return parts.join(", ") || "Keine";
}

export function Reports() {
  const { me } = useSession();
  const { values } = useUrlState();
  const filter = filterQuery(values, me.now);
  const command = useCommand();
  const preview = useApi<Schemas["IncidentPage"]>(
    "/incidents",
    { ...filter, page_size: 1 },
    { keepPreviousData: false }, // the number of another filter would be wrong
  );
  const create = (format: "csv" | "pdf" | "xlsx") =>
    void command.run("POST", "/reports", { format, filters: filter }, { format, filters: filterLink(values) });
  return (
    <>
      <PageHeader
        title="Berichte"
        intro="Störungen und Kennzahlen für die gewählten Filter. Jeder Bericht enthält Datenstand, Filter und Regelversion."
      />
      {me.role !== "AUDITOR" && (
        <>
          <FilterBar
            fields={["period", "incident_status", "priority", "code", "team", "process_type", "source", "q"]}
            searchHint="Störung oder Vorgang (exakte ID)"
          />
          <Card className="mb-4" title="Bericht erstellen">
            <p className="mb-3" data-testid="report-preview">
              {preview.error !== undefined
                ? "Die Anzahl der Störungen ist nicht bekannt."
                : preview.data
                  ? `Der Bericht enthält ${countOf(preview.data.total, "Störung", "Störungen")}.`
                  : "Die Anzahl der Störungen wird ermittelt."}
            </p>
            {preview.error !== undefined && (
              <div className="mb-3">
                <ErrorNotice error={preview.error} onRetry={() => void preview.mutate()} />
              </div>
            )}
            {command.error !== undefined && (
              <div className="mb-3">
                <ErrorNotice error={command.error} />
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              <Button variant="primary" busy={command.busy} onClick={() => create("pdf")}>
                PDF erstellen
              </Button>
              <Button disabled={command.busy} onClick={() => create("csv")}>
                CSV erstellen
              </Button>
              <Button disabled={command.busy} onClick={() => create("xlsx")}>
                Excel erstellen
              </Button>
            </div>
          </Card>
        </>
      )}
      <h2 className="mb-2 text-base font-semibold">Erstellte Berichte</h2>
      <ReportTable />
    </>
  );
}

function ReportTable() {
  return (
    <List<Report>
      path="/reports"
      caption="Erstellte Berichte"
      empty={<Empty title="Noch keine Berichte">Wählen Sie oben die Filter und erstellen Sie einen Bericht.</Empty>}
      columns={[
        {
          header: "Bericht",
          cell: (row) => <span className="font-mono text-xs whitespace-nowrap">{row.report_id}</span>,
        },
        { header: "Format", cell: (row) => row.format.toUpperCase() },
        { header: "Angewendete Filter", cell: (row) => describe(row.filters) },
        {
          header: "Störungen",
          align: "right",
          cell: (row) => formatNumber(Number(row.summary.incidents ?? 0)),
        },
        { header: "Sichtbereich", cell: (row) => (row.team_scope ? `Team ${row.team_scope}` : "Alle Teams") },
        { header: "Datenstand", cell: (row) => <When at={row.as_of} /> },
        { header: "Erstellt von", cell: (row) => row.created_by },
        {
          header: "Datei",
          cell: (row) => (
            <a href={apiUrl(`/reports/${row.id}/download`)} download={row.filename} className={buttonClass({ size: "small" })}>
              <DownloadSimpleIcon aria-hidden size={14} />
              Herunterladen
            </a>
          ),
        },
      ]}
    />
  );
}
