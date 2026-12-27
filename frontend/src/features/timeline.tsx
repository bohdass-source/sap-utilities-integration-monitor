"use client";

import { Direction, Status } from "@/components/status";
import { Empty, Facts } from "@/components/ui";
import type { Schemas } from "@/lib/api";
import { formatDateTime, formatFull, UNKNOWN } from "@/lib/format";

type Observation = Schemas["ObservationOut"];

const presence = (value: boolean | null | undefined): string =>
  value === null || value === undefined ? UNKNOWN : value ? "Vorhanden" : "Fehlt";

export function Timeline({ items, evidence = [] }: { items: Observation[]; evidence?: string[] }) {
  if (items.length === 0) return <Empty title="Noch keine Meldungen" />;
  return (
    <ol data-testid="timeline" className="divide-y divide-line">
      {items.map((item) => (
        <li key={item.id} id={item.event_id} className="grid gap-x-4 gap-y-1 px-4 py-3 md:grid-cols-[9rem_1fr_auto]">
          <div>
            <time dateTime={item.occurred_at} title={formatFull(item.occurred_at)} className="tabular-nums">
              {formatDateTime(item.occurred_at)}
            </time>
            <div className="text-xs text-muted">
              <Direction from={item.sender_role} to={item.receiver_role} />
            </div>
          </div>
          <div className="min-w-0">
            <p className="font-medium">{item.step_label}</p>
            {item.attempt_no !== null && item.attempt_no > 1 && (
              <p className="text-xs text-muted">Wiederholung {item.attempt_no - 1} durch die Quelle</p>
            )}
            {item.message_version !== null && item.message_version > 1 && (
              <p className="text-xs text-muted">Korrigierte Fassung {item.message_version}</p>
            )}
            {item.error && <p className="text-critical">{item.error}</p>}
            <details className="mt-1 text-xs">
              <summary className="text-muted hover:text-ink">
                <span className="font-mono">{item.event_id}</span>
                {item.message_id && <span className="ml-2">Nachricht {item.message_id}</span>}
                {evidence.includes(item.event_id) && <span className="ml-2 font-medium text-accent">Nachweis</span>}
              </summary>
              <div className="mt-2 rounded-md bg-raised p-3">
                <ObservationFacts item={item} />
              </div>
            </details>
          </div>
          <div className="flex flex-wrap items-start gap-1 md:justify-end">
            <Status kind="technical" code={item.technical_status} />
            {item.http_status !== null && (
              <span className="rounded-md border border-line px-2 py-0.5 text-xs tabular-nums">
                HTTP {item.http_status}
              </span>
            )}
            {item.business_outcome && <Status kind="outcome" code={item.business_outcome} />}
          </div>
        </li>
      ))}
    </ol>
  );
}

export function ObservationFacts({ item }: { item: Observation }) {
  const mono = (value: string | null | undefined) =>
    value ? <span className="font-mono text-xs">{value}</span> : UNKNOWN;
  return (
    <Facts
      items={[
        ["Ereignis", mono(item.event_id)],
        ["Nachricht", mono(item.message_id)],
        ["Logische Operation", mono(item.operation_id)],
        ["Korrelation", mono(item.correlation_id)],
        ["Quelle", mono(item.source)],
        ["Schnittstelle", mono(item.interface)],
        ["Zeitpunkt", formatFull(item.occurred_at)],
        ["Empfangen", formatFull(item.received_at)],
        ["Status der Quelle", mono(item.raw_status ?? item.technical_status)],
        ["Fehlercode", mono(item.error_code)],
        ["MaLo-ID in der Nachricht", presence(item.malo_id_present)],
        ...(item.melo_id_present === null
          ? []
          : ([["MeLo-ID in der Nachricht", presence(item.melo_id_present)]] as [string, string][])),
        ["Versuch der Quelle", item.attempt_no ?? UNKNOWN],
        ["Wiederholte Zustellungen", item.redelivery_count],
      ]}
    />
  );
}

/** Compares the proving messages field by field, so the lost value is visible at a glance. */
export function Evidence({ items, evidence }: { items: Observation[]; evidence: string[] }) {
  const proofs = evidence
    .map((id) => items.find((item) => item.event_id === id))
    .filter((item): item is Observation => item !== undefined);
  if (proofs.length === 0) {
    return <Empty title="Keine Nachweise">Für diese Störung liegen keine einzelnen Meldungen vor.</Empty>;
  }
  const rows: [string, (item: Observation) => React.ReactNode][] = [
    ["Zeitpunkt", (item) => formatFull(item.occurred_at)],
    ["Schritt", (item) => item.step_label],
    ["Richtung", (item) => <Direction from={item.sender_role} to={item.receiver_role} />],
    ["Technischer Status", (item) => <Status kind="technical" code={item.technical_status} />],
    ["HTTP", (item) => item.http_status ?? UNKNOWN],
    ["Fachliches Ergebnis", (item) => <Status kind="outcome" code={item.business_outcome} />],
    [
      "MaLo-ID",
      (item) => (
        <span className={item.malo_id_present === false ? "font-semibold text-critical" : ""}>
          {presence(item.malo_id_present)}
        </span>
      ),
    ],
    ["Fehler", (item) => item.error ?? "Keiner gemeldet"],
    ["Nachricht", (item) => <span className="font-mono text-xs">{item.message_id ?? UNKNOWN}</span>],
    ["Versuch der Quelle", (item) => item.attempt_no ?? UNKNOWN],
  ];
  return (
    <div role="region" aria-label="Nachweise im Vergleich" tabIndex={0} className="overflow-x-auto">
      <table data-testid="evidence" className="w-full border-collapse text-left">
        <caption className="sr-only">Nachweise im Vergleich</caption>
        <thead>
          <tr className="border-y border-line bg-raised text-xs">
            <th scope="col" className="px-4 py-2 font-medium text-muted">
              Merkmal
            </th>
            {proofs.map((item) => (
              <th key={item.id} scope="col" className="px-3 py-2 font-mono font-semibold whitespace-nowrap">
                {item.event_id}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, value]) => (
            <tr key={name} className="border-b border-line last:border-b-0">
              <th scope="row" className="px-4 py-2 font-normal whitespace-nowrap text-muted">
                {name}
              </th>
              {proofs.map((item) => (
                <td key={item.id} className="px-3 py-2">
                  {value(item)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
