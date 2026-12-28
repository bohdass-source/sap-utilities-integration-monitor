"use client";

import { type FormEvent, useState } from "react";

import { Direction, Status } from "@/components/status";
import { Table } from "@/components/table";
import { Badge, Button, Card, Dialog, Empty, ErrorNotice, Facts, Field, Loaded, Notice, PageHeader, TextLink } from "@/components/ui";
import { When } from "@/features/columns";
import { type Schemas, useApi } from "@/lib/api";
import { useCommand } from "@/lib/command";
import { countOf, formatFull, formatNumber, UNKNOWN } from "@/lib/format";
import { useSession } from "@/lib/session";

export function Interfaces() {
  const result = useApi<Schemas["InterfaceList"]>("/interfaces");
  return (
    <>
      <PageHeader
        title="Schnittstellen"
        intro="Wann jede Quelle zuletzt vollständig gelesen wurde und ob der Abruf funktioniert."
      />
      <Loaded result={result}>
        {(data) => (
          <div className="space-y-4">
            {data.dead_jobs > 0 && (
              <Notice tone="critical">
                {formatNumber(data.dead_jobs)} Verarbeitungsaufträge sind endgültig gescheitert. Die Betriebsanleitung
                beschreibt die Diagnose.
              </Notice>
            )}
            <Card flush>
              <Table
                caption="Schnittstellen"
                rows={data.items}
                rowKey={(row) => row.id}
                columns={[
                  {
                    header: "Schnittstelle",
                    cell: (row) => (
                      <>
                        <TextLink href={`/schnittstellen/${row.id}`} className="font-mono text-xs whitespace-nowrap">
                          {row.interface_id}
                        </TextLink>
                        <span className="block">{row.name}</span>
                      </>
                    ),
                  },
                  { header: "Richtung", cell: (row) => <Direction from={row.sender_role} to={row.receiver_role} /> },
                  { header: "Quelle", cell: (row) => row.source_name },
                  { header: "Aktualität", cell: (row) => <Status kind="freshness" code={row.freshness} /> },
                  { header: "Zuletzt gelesen", cell: (row) => <When at={row.last_success_at} /> },
                  { header: "Letzter Fehler", cell: (row) => <LastError item={row} /> },
                  { header: "Nachrichten", align: "right", cell: (row) => formatNumber(row.message_count) },
                  {
                    header: "Fehlgeschlagen",
                    align: "right",
                    cell: (row) => (
                      <TextLink href={`/nachrichten?interface=${row.interface_id}&status=FAILED`}>
                        {formatNumber(row.failed_count)}
                      </TextLink>
                    ),
                  },
                ]}
              />
            </Card>
            {data.rejected_total > 0 && <Rejected items={data.rejected} total={data.rejected_total} />}
            <Card title="Anbindung an SAP">
              <ul className="space-y-2">
                {data.connectors.map((connector) => (
                  <li key={connector.name} className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{connector.name}</span>
                    <Badge
                      label={
                        connector.configured
                          ? { text: "Eingerichtet", tone: "info", icon: "check" }
                          : { text: "Nicht konfiguriert", tone: "neutral", icon: "prohibit" }
                      }
                    />
                    <span className="w-full text-muted">{connector.note_de}</span>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        )}
      </Loaded>
    </>
  );
}

/** Entries that arrived but could not be interpreted. Until somebody has checked them, they hold deadlines open. */
function Rejected({ items, total }: { items: Schemas["RejectedOut"][]; total: number }) {
  const { me } = useSession();
  const [chosen, setChosen] = useState<Schemas["RejectedOut"] | null>(null);
  const command = useCommand();
  const close = () => {
    setChosen(null);
    command.reset();
  };
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!chosen) return;
    const reason = String(new FormData(event.currentTarget).get("reason")).trim();
    if ((await command.run("POST", `/rejected/${chosen.id}/acknowledge`, { reason })) === "done") close();
  };
  return (
    <Card title="Nicht lesbare Einträge" flush>
      <p className="px-4 pb-3 text-muted">
        {countOf(total, "Eintrag entspricht", "Einträge entsprechen")} nicht dem Ereignisvertrag. Der Inhalt wird nicht
        gespeichert. Solange ein Eintrag ungeprüft ist, gilt der Zeitraum danach für diese Quelle als nicht vollständig
        beobachtet.
        {total > items.length && ` Angezeigt werden die ältesten ${formatNumber(items.length)}.`}
      </p>
      <Table
        caption="Nicht lesbare Einträge"
        rows={items}
        rowKey={(row) => row.id}
        columns={[
          { header: "Quelle", cell: (row) => <span className="font-mono text-xs">{row.source}</span> },
          { header: "Referenz", cell: (row) => <span className="font-mono text-xs">{row.reference}</span> },
          { header: "Grund", cell: (row) => <span className="font-mono text-xs">{row.error}</span> },
          { header: "Zeitpunkt", cell: (row) => (row.occurred_at ? <When at={row.occurred_at} /> : UNKNOWN) },
          ...(me.role === "AUDITOR"
            ? []
            : [
                {
                  header: "Aktion",
                  cell: (row: Schemas["RejectedOut"]) => (
                    <Button size="small" aria-label={`${row.reference} als geprüft markieren`} onClick={() => setChosen(row)}>
                      Als geprüft markieren
                    </Button>
                  ),
                },
              ]),
        ]}
      />
      <Dialog title="Eintrag als geprüft markieren" open={chosen !== null} onClose={close}>
        <form onSubmit={submit} className="space-y-3">
          <p>
            Prüfen Sie den Eintrag <span className="font-mono text-xs">{chosen?.reference}</span> im Quellsystem. Danach
            werden die Fristen dieser Quelle wieder bewertet.
          </p>
          <Field label="Ergebnis der Prüfung" hint="Mindestens 10 Zeichen. Der Text erscheint im Audit-Protokoll.">
            {(props) => <textarea {...props} name="reason" rows={3} required minLength={10} maxLength={500} />}
          </Field>
          {command.error !== undefined && <ErrorNotice error={command.error} />}
          <div className="flex justify-end gap-2">
            <Button onClick={close}>Abbrechen</Button>
            <Button type="submit" variant="primary" busy={command.busy}>
              Prüfung speichern
            </Button>
          </div>
        </form>
      </Dialog>
    </Card>
  );
}

function LastError({ item }: { item: Schemas["InterfaceItem"] }) {
  if (!item.last_error_code) return <span className="text-muted">Keiner</span>;
  return (
    <span className="text-critical">
      {item.last_http_status ? `HTTP ${item.last_http_status}` : item.last_error_code}
    </span>
  );
}

export function InterfaceView({ interfaceId }: { interfaceId: string }) {
  const { me } = useSession();
  const result = useApi<Schemas["InterfaceDetail"]>(`/interfaces/${encodeURIComponent(interfaceId)}`);
  const command = useCommand();
  return (
    <>
      <TextLink href="/schnittstellen" className="mb-3 inline-block">
        Zurück zu den Schnittstellen
      </TextLink>
      <Loaded result={result}>
        {({ interface: item, attempts, checkpoint_at, checkpoint_position }) => (
          <>
            <PageHeader title={item.interface_id} intro={item.name}>
              <Status kind="freshness" code={item.freshness} />
              {me.role !== "AUDITOR" && (
                <Button
                  busy={command.busy}
                  onClick={() => void command.run("POST", `/interfaces/${item.id}/refresh`)}
                >
                  Erneut prüfen
                </Button>
              )}
            </PageHeader>
            {command.error !== undefined && (
              <div className="mb-4">
                <ErrorNotice error={command.error} />
              </div>
            )}
            <div className="grid items-start gap-4 xl:grid-cols-2">
              <Card title="Quelle">
                <Facts
                  items={[
                    ["Name", item.source_name],
                    ["Kennung", <span key="s" className="font-mono text-xs">{item.source}</span>],
                    ["Zuletzt vollständig gelesen", formatFull(item.last_success_at)],
                    ["Letzter Versuch", formatFull(item.last_attempt_at)],
                    ["Letzter Fehler", <LastError key="e" item={item} />],
                    ["Gelesen bis Position", checkpoint_position ?? UNKNOWN],
                    ["Gelesen bis Zeitpunkt", formatFull(checkpoint_at)],
                    ["Umfang der Daten", item.capabilities_note],
                  ]}
                />
                <p className="mt-3 text-muted">
                  „Erneut prüfen“ liest nur vorhandene Protokolle. Fachliche Nachrichten werden dadurch weder gesendet
                  noch wiederholt.
                </p>
              </Card>
              <Card title="Letzte Leseversuche" flush>
                <Table
                  caption="Letzte Leseversuche"
                  rows={attempts}
                  rowKey={(row) => `${row.run_id}-${row.attempt_no}-${row.at}-${row.items}`}
                  empty={<Empty title="Noch kein Leseversuch" />}
                  columns={[
                    { header: "Zeitpunkt", cell: (row) => <When at={row.at} /> },
                    { header: "Ergebnis", cell: (row) => <Status kind="read" code={row.outcome} /> },
                    { header: "HTTP", align: "right", cell: (row) => row.http_status ?? UNKNOWN },
                    { header: "Leseversuch", align: "right", cell: (row) => row.attempt_no },
                    { header: "Einträge", align: "right", cell: (row) => formatNumber(row.items) },
                  ]}
                />
              </Card>
            </div>
          </>
        )}
      </Loaded>
    </>
  );
}
