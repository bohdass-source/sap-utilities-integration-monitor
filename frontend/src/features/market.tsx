"use client";

import { type FormEvent, useState } from "react";

import { FilterBar } from "@/components/filters";
import { Direction, Status } from "@/components/status";
import { Button, Dialog, Empty, ErrorNotice, Field, Loaded, PageHeader } from "@/components/ui";
import { QuarantineList } from "@/features/case-view";
import { deadlineColumns, processColumns, When } from "@/features/columns";
import { useCommand } from "@/features/incident-actions";
import { List, useRememberList } from "@/features/list-page";
import { type Schemas, send, useApi } from "@/lib/api";
import { UNKNOWN } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useUrlState } from "@/lib/url-state";

type Observation = Schemas["ObservationOut"];

export function MarketCommunication() {
  useRememberList("/prozesse");
  const { me } = useSession();
  const { values, set } = useUrlState();
  const technical = me.role !== "FACHBEREICH";
  const views: [string, string][] = [
    ["vorgaenge", "Vorgänge"],
    ["antworten", "Fehlende Antworten"],
    ...(technical
      ? ([
          ["offen", "Nicht zugeordnet"],
          ["quarantaene", "Quarantäne"],
        ] as [string, string][])
      : []),
  ];
  const view = views.some(([key]) => key === values.ansicht) ? values.ansicht : "vorgaenge";
  return (
    <>
      <PageHeader
        title="Marktkommunikation"
        intro="Austausch zwischen Lieferant, Netzbetreiber und Messstellenbetreiber nach Partner und Richtung."
      />
      <div role="group" aria-label="Ansicht" className="mb-4 flex flex-wrap gap-2">
        {views.map(([key, name]) => (
          <Button
            key={key}
            aria-pressed={view === key}
            variant={view === key ? "primary" : "secondary"}
            onClick={() => set({ ansicht: key, page: null, sort: null, direction: null })}
          >
            {name}
          </Button>
        ))}
      </div>
      {view === "vorgaenge" && (
        <List<Schemas["ProcessItem"]>
          path="/processes"
          caption="Vorgänge der Marktkommunikation"
          fields={["sender", "receiver", "partner", "process_type", "interface", "period", "q"]}
          columns={processColumns}
          defaultSort="last_event_at"
        />
      )}
      {view === "antworten" && (
        <List<Schemas["DeadlineItem"]>
          path="/deadlines"
          caption="Fehlende Antworten"
          fields={["sender", "receiver", "partner", "process_type", "interface", "period", "q"]}
          columns={deadlineColumns}
          defaultSort="breach_at"
          extraQuery={{ status: "OVERDUE" }}
          empty={<Empty title="Keine überfälligen Antworten">Für diese Auswahl fehlt keine Antwort.</Empty>}
        />
      )}
      {view === "offen" && <Unlinked />}
      {view === "quarantaene" && <Quarantined />}
    </>
  );
}

function Unlinked() {
  const { me } = useSession();
  const [chosen, setChosen] = useState<Observation | null>(null);
  const command = useCommand();
  const canLink = me.role === "ADMIN" || me.role === "SAP_CONSULTANT";
  const close = () => {
    setChosen(null);
    command.reset();
  };
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!chosen) return;
    const form = new FormData(event.currentTarget);
    const done = await command.run(() =>
      send("POST", `/observations/${chosen.id}/link`, {
        process_id: String(form.get("process_id")).trim(),
        reason: String(form.get("reason")).trim(),
        expected_version: chosen.version,
      }),
    );
    if (done) close();
  };
  return (
    <>
      <FilterBar fields={["period"]} />
      <List<Observation>
        path="/observations/unlinked"
        caption="Nicht zugeordnete Meldungen"
        empty={<Empty title="Alle Meldungen sind zugeordnet" />}
        columns={[
          {
            header: "Ereignis",
            cell: (row) => (
              <>
                <span className="font-mono text-xs whitespace-nowrap">{row.event_id}</span>
                <span className="block text-xs text-muted">{row.step_label}</span>
              </>
            ),
          },
          { header: "Richtung", cell: (row) => <Direction from={row.sender_role} to={row.receiver_role} /> },
          { header: "Zuordnung", cell: (row) => <Status kind="link" code={row.link_state} /> },
          { header: "Grund", cell: (row) => row.link_reason ?? "Der Bezug ist noch nicht eingetroffen." },
          {
            header: "Korrelation",
            cell: (row) => <span className="font-mono text-xs">{row.correlation_id ?? UNKNOWN}</span>,
          },
          { header: "Zeitpunkt", cell: (row) => <When at={row.occurred_at} /> },
          ...(canLink
            ? [
                {
                  header: "Aktion",
                  cell: (row: Observation) => (
                    <Button size="small" onClick={() => setChosen(row)}>
                      Zuordnen
                    </Button>
                  ),
                },
              ]
            : []),
        ]}
      />
      <Dialog title="Meldung zuordnen" open={chosen !== null} onClose={close}>
        <form onSubmit={submit} className="space-y-3">
          <p>
            <span className="font-mono text-xs">{chosen?.event_id}</span>, {chosen?.step_label}
          </p>
          <Field label="Vorgang" hint="Exakte ID, zum Beispiel PROC-2026-00482">
            {(props) => <input {...props} name="process_id" required maxLength={120} />}
          </Field>
          <Field label="Begründung" hint="Mindestens 10 Zeichen. Der Text erscheint im Audit-Protokoll.">
            {(props) => <textarea {...props} name="reason" rows={3} required minLength={10} maxLength={500} />}
          </Field>
          {command.error !== undefined && <ErrorNotice error={command.error} />}
          <div className="flex justify-end gap-2">
            <Button onClick={close}>Abbrechen</Button>
            <Button type="submit" variant="primary" busy={command.busy}>
              Zuordnung speichern
            </Button>
          </div>
        </form>
      </Dialog>
    </>
  );
}

function Quarantined() {
  const result = useApi<Schemas["QuarantineOut"][]>("/quarantine");
  return (
    <Loaded result={result}>
      {(items) => (items.length ? <QuarantineList items={items} /> : <Empty title="Die Quarantäne ist leer" />)}
    </Loaded>
  );
}
