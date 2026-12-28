"use client";

import Link from "next/link";

import { FilterBar } from "@/components/filters";
import { Status } from "@/components/status";
import { Table } from "@/components/table";
import { Card, Empty, Loaded, PageHeader, TextLink } from "@/components/ui";
import { incidentColumns } from "@/features/columns";
import { useRememberList } from "@/features/list-page";
import { MessageChart } from "@/features/message-chart";
import { apiUrl, type Schemas, useApi } from "@/lib/api";
import { filterLink, filterQuery } from "@/lib/filter-query";
import { countOf, formatDateTime, formatDuration, formatNumber, formatPercent } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useUrlState } from "@/lib/url-state";

type Data = Schemas["OverviewOut"];

export function Overview() {
  useRememberList("/stoerungen");
  const { values } = useUrlState();
  const { me } = useSession();
  const filter = filterQuery(values, me.now);
  const result = useApi<Data>("/overview", filter);
  /** The same filter goes along, so the list shows exactly the counted rows. */
  const to = (path: string, extra: Record<string, string>) =>
    apiUrl("", { ...filterLink(values), ...extra }).replace("/api/v1", path);

  return (
    <>
      <PageHeader title="Übersicht" intro="Was jetzt Aufmerksamkeit braucht." />
      <FilterBar fields={["period", "source", "team"]} />
      <Loaded result={result}>
        {({ figures, queue, series, sources }) => {
          const technical = figures.technical_failure;
          const finished = technical.failed + technical.completed;
          return (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <Figure
                  test="active"
                  name="Aktive Störungen"
                  value={formatNumber(figures.active_incidents)}
                  note="Offen, angenommen oder in Bearbeitung"
                  href={to("/stoerungen", { status: "ACTIVE" })}
                />
                <Figure
                  test="critical"
                  name="Kritische Störungen"
                  value={formatNumber(figures.critical_incidents)}
                  note="Aktiv mit höchster Priorität"
                  href={to("/stoerungen", { status: "ACTIVE", priority: "KRITISCH" })}
                />
                <Figure
                  test="overdue"
                  name="Überfällige Antworten"
                  value={formatNumber(figures.overdue_waits)}
                  note="Interne Frist verletzt, Antwort fehlt"
                  href={to("/fristen", { status: "OVERDUE" })}
                />
                <Figure
                  test="failure-rate"
                  name="Technische Fehlerquote"
                  value={formatPercent(technical.rate)}
                  note={`${formatNumber(technical.failed)} von ${formatNumber(finished)} abgeschlossenen Nachrichten`}
                  href={to("/nachrichten", { status: "FAILED" })}
                />
              </div>
              <Card
                title="Dringendste Störungen"
                flush
                action={<TextLink href={to("/stoerungen", { status: "ACTIVE" })}>Alle aktiven Störungen</TextLink>}
              >
                <Table
                  caption="Dringendste Störungen"
                  columns={incidentColumns.map((column) => ({ ...column, sort: undefined }))}
                  rows={queue}
                  rowKey={(row) => row.id}
                  empty={<Empty title="Keine aktiven Störungen">Für diese Auswahl ist nichts zu tun.</Empty>}
                />
              </Card>
              <div className="grid items-start gap-4 xl:grid-cols-2">
                <Card title={series.unit === "hour" ? "Nachrichten je Stunde" : "Nachrichten je Tag"}>
                  <MessageChart series={series} />
                </Card>
                <div className="space-y-4">
                  <Card title="Aktualität der Quellen">
                    <ul className="divide-y divide-line">
                      {sources.map((source) => (
                        <li key={source.source} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                          <span className="min-w-0 flex-1 basis-48">{source.name}</span>
                          <Status kind="freshness" code={source.freshness} />
                          <span className="w-full text-xs text-muted">
                            Zuletzt vollständig gelesen: {formatDateTime(source.last_success_at)}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </Card>
                  <Card title="Weitere Kennzahlen">
                    <More figures={figures} to={to} />
                  </Card>
                </div>
              </div>
            </div>
          );
        }}
      </Loaded>
    </>
  );
}

function Figure(props: { test: string; name: string; value: string; note: string; href: string }) {
  return (
    <Link
      href={props.href}
      data-testid={`figure-${props.test}`}
      className="rounded-lg border border-line bg-surface p-4 transition-colors duration-200 ease-settle hover:border-accent hover:bg-raised"
    >
      <span className="block text-xs font-medium text-muted">{props.name}</span>
      <span className="block text-3xl font-semibold" data-testid="value">
        {props.value}
      </span>
      <span className="block text-xs text-muted">{props.note}</span>
    </Link>
  );
}

function More({
  figures,
  to,
}: {
  figures: Data["figures"];
  to: (path: string, extra: Record<string, string>) => string;
}) {
  const { processes } = figures;
  const outside = Object.values(figures.technical_failure.outside_denominator).reduce((a, b) => a + b, 0);
  const count = (path: string, status: string, value: number | undefined) => (
    <TextLink href={to(path, { status })}>{formatNumber(value ?? 0)}</TextLink>
  );
  const duration = (value: Schemas["DurationFigure"]) =>
    value.sample_size === 0
      ? `Keine Daten, ${formatNumber(value.open_intervals)} noch offen`
      : `Median ${formatDuration(value.median_seconds)}, p95 ${formatDuration(value.p95_seconds)} aus ${countOf(value.sample_size, "Störung", "Störungen")}, ${formatNumber(value.open_intervals)} noch offen`;
  const rows: [string, React.ReactNode][] = [
    ["Warten auf Antwort", count("/prozesse", "WAITING_FOR_REPLY", processes.WAITING_FOR_REPLY)],
    ["Fachlich abgelehnt", count("/prozesse", "REJECTED", processes.REJECTED)],
    ["Ergebnis unbekannt", count("/prozesse", "UNKNOWN", processes.UNKNOWN)],
    ["Verletzte Fristen gesamt", count("/fristen", "VIOLATED", figures.violated_deadlines)],
    ["Wiederholte Zustellungen", formatNumber(figures.redeliveries)],
    ["Nachrichten ohne Endstatus", formatNumber(outside)],
    ["Zeit bis zur ersten Zuweisung", duration(figures.time_to_assign)],
    ["Zeit bis zur ersten Lösung", duration(figures.time_to_resolve)],
  ];
  return (
    <dl className="divide-y divide-line">
      {rows.map(([name, value]) => (
        <div key={name} className="flex flex-wrap justify-between gap-x-4 py-2">
          <dt className="text-muted">{name}</dt>
          <dd className="tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
