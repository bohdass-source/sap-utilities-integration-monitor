"use client";

import { FilterBar } from "@/components/filters";
import { Card, Empty, Loaded, PageHeader, TextLink } from "@/components/ui";
import { apiUrl, type Schemas, useApi } from "@/lib/api";
import { filterLink, filterQuery } from "@/lib/filter-query";
import { formatNumber, formatPercent } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useUrlState } from "@/lib/url-state";

export function Analysis() {
  const { values } = useUrlState();
  const { me } = useSession();
  const filter = filterQuery(values, me.now);
  const result = useApi<Schemas["AnalysisOut"]>("/analysis", filter);
  const to = (path: string, extra: Record<string, string>) =>
    apiUrl("", { ...filterLink(values), ...extra }).replace("/api/v1", path);
  return (
    <>
      <PageHeader title="Fehleranalyse" intro="Ursachen gruppieren und Schnittstellen vergleichen." />
      <FilterBar fields={["period", "process_type", "partner", "source", "interface", "team"]} />
      <Loaded result={result}>
        {({ causes, interfaces }) => {
          const largest = Math.max(1, ...causes.map((cause) => cause.total));
          return (
            <div className="grid items-start gap-4 xl:grid-cols-2">
              <Card title="Störungen nach Ursache" flush>
                {causes.length === 0 ? (
                  <Empty title="Keine Störungen in dieser Auswahl" />
                ) : (
                  <table className="w-full text-left">
                    <caption className="sr-only">Störungen nach Ursache</caption>
                    <Head names={["Ursache", "Aktiv", "Gesamt"]} />
                    <tbody>
                      {causes.map((cause) => (
                        <tr key={cause.code} className="border-b border-line last:border-b-0">
                          <td className="px-4 py-2">
                            <TextLink href={to("/stoerungen", { code: cause.code })}>{cause.title}</TextLink>
                            <span className="block text-xs text-muted">
                              {cause.category}, {cause.owner_team}
                            </span>
                            <Share value={cause.total / largest} />
                          </td>
                          <td className="px-4 py-2 text-right tabular-nums">{formatNumber(cause.active)}</td>
                          <td className="px-4 py-2 text-right tabular-nums">{formatNumber(cause.total)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Card>
              <Card title="Technische Fehlerquote je Schnittstelle" flush>
                {interfaces.length === 0 ? (
                  <Empty title="Keine Nachrichten in dieser Auswahl" />
                ) : (
                  <table className="w-full text-left">
                    <caption className="sr-only">Technische Fehlerquote je Schnittstelle</caption>
                    <Head names={["Schnittstelle", "Fehlgeschlagen", "Quote"]} />
                    <tbody>
                      {interfaces.map((item) => (
                        <tr key={item.interface_id} className="border-b border-line last:border-b-0">
                          <td className="px-4 py-2">
                            <TextLink
                              href={to("/nachrichten", { interface: item.interface_id, status: "FAILED" })}
                              className="font-mono text-xs"
                            >
                              {item.interface_id}
                            </TextLink>
                            <span className="block text-xs text-muted">{item.name}</span>
                            <Share value={item.rate ?? 0} />
                          </td>
                          <td className="px-4 py-2 text-right tabular-nums">
                            {formatNumber(item.failed)} von {formatNumber(item.failed + item.completed)}
                          </td>
                          <td className="px-4 py-2 text-right tabular-nums">{formatPercent(item.rate)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Card>
            </div>
          );
        }}
      </Loaded>
    </>
  );
}

function Head({ names }: { names: string[] }) {
  return (
    <thead>
      <tr className="border-y border-line bg-raised text-xs text-muted">
        {names.map((name, index) => (
          <th key={name} scope="col" className={`px-4 py-2 font-medium ${index ? "text-right" : ""}`}>
            {name}
          </th>
        ))}
      </tr>
    </thead>
  );
}

const Share = ({ value }: { value: number }) => (
  <span aria-hidden className="mt-1 block h-2 max-w-72">
    <span
      className="block h-2 rounded-r-sm"
      style={{ width: `${value * 100}%`, background: "var(--chart-main)" }}
    />
  </span>
);
