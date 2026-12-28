"use client";

import { ArrowLeftIcon } from "@phosphor-icons/react";
import { type ReactNode, useState, useSyncExternalStore } from "react";

import { Direction, Status } from "@/components/status";
import { Card, Empty, Facts, isRefused, Loaded, Notice, PageHeader, TextLink } from "@/components/ui";
import { Explanation } from "@/features/explanation";
import { DemoRelease, IncidentActions } from "@/features/incident-actions";
import { Evidence, Timeline } from "@/features/timeline";
import { type Schemas, useApi } from "@/lib/api";
import { countOf, formatDateTime, formatFull, UNKNOWN } from "@/lib/format";
import { fieldNames, fieldValue, incidentEvents, incidentStatus, lookup, openAnswer, priority, resolutionKinds } from "@/lib/labels";
import { useUrlState } from "@/lib/url-state";

type Process = Schemas["ProcessDetail"];
type Incident = Schemas["IncidentDetail"];

const ACTIVE = ["OPEN", "ACKNOWLEDGED", "IN_PROGRESS"];

/** Entry through the process: the most relevant incident is shown with it. */
export function ProcessCase({ processId }: { processId: string }) {
  const { values } = useUrlState();
  const [kept, setKept] = useState<string>();
  const process = useApi<Process>(`/processes/${encodeURIComponent(processId)}`);
  const incidents = process.data?.incidents ?? [];
  const chosen =
    incidents.find((i) => i.incident_key === (values.stoerung ?? kept)) ??
    incidents.find((i) => ACTIVE.includes(i.status)) ??
    incidents[0];
  // An incident that opens later must not replace the one somebody is working on.
  if (chosen && chosen.incident_key !== kept) setKept(chosen.incident_key);
  const others = incidents.filter((i) => ACTIVE.includes(i.status) && i !== chosen);
  return (
    <>
      <BackLink section="/prozesse" text="Zurück zum Prozessmonitor" />
      <Loaded result={process}>
        {(data) => (
          <>
            {others.length > 0 && (
              <div className="mb-4">
                <Notice tone="warning">
                  Zu diesem Vorgang {others.length === 1 ? "ist eine weitere Störung" : "sind weitere Störungen"} aktiv:{" "}
                  {others.map((item) => (
                    <TextLink key={item.id} href={`?stoerung=${item.incident_key}`} className="mr-2">
                      {item.incident_key}
                    </TextLink>
                  ))}
                </Notice>
              </div>
            )}
            <Case process={data} incidentKey={chosen?.incident_key} />
          </>
        )}
      </Loaded>
    </>
  );
}

/** Entry through the incident, which may also concern a whole source without a single process. */
export function IncidentCase({ incidentId }: { incidentId: string }) {
  const incident = useApi<Incident>(`/incidents/${encodeURIComponent(incidentId)}`);
  const processKey = incident.data?.incident.process_id;
  const process = useApi<Process>(processKey ? `/processes/${encodeURIComponent(processKey)}` : null);
  return (
    <>
      <BackLink section="/stoerungen" text="Zurück zur Störungsliste" />
      <Loaded result={incident}>
        {(data) => {
          if (!processKey) return <SourceCase detail={data} />;
          return (
            <Loaded result={process}>
              {(found) => <Case process={found} incidentKey={data.incident.incident_key} />}
            </Loaded>
          );
        }}
      </Loaded>
    </>
  );
}

const subscribe = () => () => undefined;

export function BackLink({ section, text }: { section: string; text: string }) {
  // The list stores its address, so going back restores filters, sorting and page.
  const href = useSyncExternalStore(
    subscribe,
    () => sessionStorage.getItem(`list:${section}`) ?? section,
    () => section,
  );
  return (
    <TextLink href={href} className="mb-3 inline-flex items-center gap-1 no-underline">
      <ArrowLeftIcon aria-hidden size={14} />
      {text}
    </TextLink>
  );
}

function Case({ process: data, incidentKey }: { process: Process; incidentKey?: string }) {
  const { process } = data;
  // The stream does not report an incident to people who may no longer see it, so ask now and then.
  const incident = useApi<Incident>(incidentKey ? `/incidents/${incidentKey}` : null, {}, { refreshInterval: 60_000 });
  const timeline = useApi<Schemas["TimelineOut"]>(`/processes/${encodeURIComponent(process.process_id)}/timeline`);
  // While another incident is loading, the data of the previous one is still there.
  const current = incident.data?.incident.incident_key === incidentKey && !isRefused(incident.error);
  const detail = current ? incident.data : undefined;
  return (
    <>
      <PageHeader
        title={<span data-testid="process-id">{process.process_id}</span>}
        intro={
          <>
            {process.process_type}, {process.supplier ?? UNKNOWN} und {process.partner ?? UNKNOWN},{" "}
            <Direction from={process.sender_role} to={process.receiver_role} />
          </>
        }
      />
      <Layers data={data} incident={detail?.incident ?? data.incidents.find((i) => i.incident_key === incidentKey)} />
      {data.needs_review && (
        <div className="mb-4">
          <Notice tone="warning">
            Zwei Meldungen widersprechen sich ohne erkennbare Reihenfolge. Prüfen Sie die Chronologie.
          </Notice>
        </div>
      )}
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-4">
          {incidentKey && (
            <Loaded result={incident} rows={4}>
              {(loaded) => <Finding detail={loaded} process={data} />}
            </Loaded>
          )}
          {detail && detail.quarantine.length > 0 && <QuarantineList items={detail.quarantine} />}
          <Views process={data} incident={incidentKey ? incident : undefined} timeline={timeline} />
        </div>
        <div className="min-w-0 space-y-4">
          {detail && <IncidentActions key={detail.incident.incident_key} detail={detail} />}
          {data.demo_release && <DemoRelease release={data.demo_release} />}
          {detail?.can_explain && (
            <Card title="Erklärung">
              <Explanation
                key={detail.incident.incident_key}
                incident={detail.incident.incident_key}
                questions={detail.questions}
              />
            </Card>
          )}
          {!incidentKey && (
            <Card title="Störungen">
              <p className="text-muted">Zu diesem Vorgang gibt es keine eigene Störung.</p>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}

/** The three independent layers side by side: a delivered message is not a finished process. */
function Layers({ data, incident }: { data: Process; incident?: Schemas["IncidentItem"] }) {
  const { process } = data;
  const source = data.source_incidents;
  const layers: { name: string; test: string; status: ReactNode; lines: ReactNode[] }[] = [
    {
      name: "Technische Verarbeitung",
      test: "layer-technical",
      status: <Status kind="technical" code={process.technical_status} />,
      lines: [
        data.last_http_status ? `Letzte Antwort HTTP ${data.last_http_status}` : "Kein HTTP-Status gemeldet",
        data.last_error ?? "Kein technischer Fehler gemeldet",
      ],
    },
    {
      name: "Fachlicher Vorgang",
      test: "layer-business",
      status: <Status kind="business" code={process.business_status} />,
      lines: [
        `Aktueller Schritt: ${process.current_step_label}`,
        process.waiting_since
          ? `Wartet seit ${formatDateTime(process.waiting_since)}`
          : data.completed_at
            ? `Abgeschlossen ${formatDateTime(data.completed_at)}`
            : "Keine offene Wartezeit",
      ],
    },
    {
      name: "Störung",
      test: "layer-incident",
      status: incident ? <Status kind="incident" code={incident.status} /> : <span>Keine eigene Störung</span>,
      lines: [
        ...(incident
          ? [
              `${incident.incident_key}, Priorität ${lookup(priority, incident.priority).text}`,
              incident.assignee
                ? `Bearbeitung: ${incident.assignee}`
                : `Team ${incident.owner_team}, keiner Person zugewiesen`,
            ]
          : source.length === 0
            ? [
                process.business_status === "UNKNOWN"
                  ? "Der Zustand des Vorgangs ist unbekannt"
                  : "Der Vorgang verlief bisher ohne Störung",
              ]
            : []),
        ...source.map((item) => (
          <span key={item.id}>
            Quelle gestört: <TextLink href={`/stoerungen/${item.incident_key}`}>{item.incident_key}</TextLink>
          </span>
        )),
      ],
    },
  ];
  return (
    <dl className="mb-4 grid gap-3 md:grid-cols-3">
      {layers.map((layer) => (
        <div key={layer.name} data-testid={layer.test} className="rounded-lg border border-line bg-surface p-4">
          <dt className="mb-2 text-xs font-medium text-muted">{layer.name}</dt>
          <dd>
            {layer.status}
            {layer.lines.map((line, index) => (
              <p key={index} className="mt-1">
                {line}
              </p>
            ))}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function attempts(incident: Schemas["IncidentItem"]): string {
  const { occurrence_count: total, source_retry_count: retries } = incident;
  if (!incident.process_id) return `${countOf(total, "gescheiterter Leseversuch", "gescheiterte Leseversuche")}.`;
  if (retries === 0) return `${countOf(total, "Vorkommen", "Vorkommen")}, keine Wiederholung durch die Quelle.`;
  return `${countOf(total, "Fehlversuch", "Fehlversuche")}, davon ${countOf(retries, "Wiederholung", "Wiederholungen")} durch die Quelle.`;
}

function Finding({ detail, process }: { detail: Incident; process?: Process }) {
  const { incident } = detail;
  const items: [string, ReactNode][] = [
    ["Fehlerkategorie", incident.category],
    ["Priorität", <Status key="p" kind="priority" code={incident.priority} />],
    ...(process ? ([["Betroffener Prozess", process.process.process_type]] as [string, ReactNode][]) : []),
    ["Feststellung", detail.finding_de],
    ["Mögliche Ursache", detail.hypothesis_de ?? "Ursache unbekannt. Es fehlen Nachweise."],
    ["Empfohlene Maßnahme", detail.actions_de.join(" ")],
    ["Automatische Wiederholung", detail.retry_text_de],
    ["Zuständige Abteilung", incident.owner_team],
    [
      "Schnittstelle",
      <span key="i" className="font-mono text-xs">
        {incident.interface ?? incident.source}
      </span>,
    ],
    [
      "Nachweise",
      <span key="e" className="font-mono text-xs">
        {detail.evidence_ids.join(", ") || "Keine"}
      </span>,
    ],
    [
      "Fehlversuche",
      <span key="r" data-testid="retries">
        {attempts(incident)} Der Monitor hat nichts gesendet.
      </span>,
    ],
    [
      "Regel und Anleitung",
      <span key="g">
        <span className="font-mono text-xs">{incident.rule_code}</span>
        {detail.runbook && (
          <>
            {", "}
            <TextLink href={`/anleitungen/${detail.runbook.code}`}>
              {detail.runbook.code} {detail.runbook.title}
            </TextLink>
          </>
        )}
      </span>,
    ],
  ];
  if (detail.resolution_text) {
    const kind = detail.resolution_kind ? `${resolutionKinds[detail.resolution_kind]}. ` : "";
    items.push(["Dokumentierte Lösung", `${kind}${detail.resolution_text}`]);
  }
  if (incident.recovered_at) {
    items.push([
      "Wiederherstellung",
      `Belegt seit ${formatFull(incident.recovered_at)}${detail.recovery_event_id ? ` durch ${detail.recovery_event_id}` : ""}`,
    ]);
  }
  return (
    <Card title={incident.title} data-testid="finding">
      <Facts items={items} />
      {detail.episodes.length > 0 && (
        <p className="mt-3">
          Weitere Episoden derselben Störung:{" "}
          {detail.episodes.map((episode) => (
            <TextLink key={episode.key} href={`/stoerungen/${episode.key}`} className="mr-2">
              {episode.key} ({lookup(incidentStatus, episode.name).text})
            </TextLink>
          ))}
        </p>
      )}
    </Card>
  );
}

function Views({
  process,
  incident,
  timeline,
}: {
  process: Process;
  incident?: { data?: Incident; error?: unknown; mutate: () => unknown };
  timeline: { data?: Schemas["TimelineOut"]; error?: unknown; mutate: () => unknown };
}) {
  const { values, set } = useUrlState();
  // All tabs are there from the start. If they waited for the incident, they would move under the cursor.
  const views: [string, string][] = [
    ["verlauf", "Verlauf"],
    ...(incident ? ([["nachweise", "Nachweise"]] as [string, string][]) : []),
    ["fristen", "Fristen"],
    ...(incident ? ([["bearbeitung", "Bearbeitung"]] as [string, string][]) : []),
    ["stoerungen", `Alle Störungen (${process.incidents.length})`],
  ];
  const view = views.some(([key]) => key === values.ansicht) ? values.ansicht : "verlauf";
  return (
    <section className="rounded-lg border border-line bg-surface">
      <div role="tablist" aria-label="Ansichten des Vorgangs" className="flex overflow-x-auto border-b border-line px-2">
        {views.map(([key, name]) => (
          <button
            key={key}
            type="button"
            role="tab"
            id={`tab-${key}`}
            aria-selected={view === key}
            aria-controls="tab-panel"
            tabIndex={view === key ? 0 : -1}
            onClick={() => set({ ansicht: key })}
            onKeyDown={(event) => {
              const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
              if (!step) return;
              const index = views.findIndex(([other]) => other === key);
              const target = views[(index + step + views.length) % views.length]?.[0];
              set({ ansicht: target });
              document.getElementById(`tab-${target}`)?.focus();
            }}
            className={`-mb-px border-b-2 px-3 py-2 whitespace-nowrap focus-visible:-outline-offset-2 ${
              view === key ? "border-accent font-semibold text-accent" : "border-transparent hover:text-accent"
            }`}
          >
            {name}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="tab-panel" aria-labelledby={`tab-${view}`}>
        {view === "verlauf" && (
          <Loaded result={timeline}>
            {(data) => <Timeline items={data.items} evidence={incident?.data?.evidence_ids} />}
          </Loaded>
        )}
        {view === "nachweise" && incident && (
          <Loaded result={timeline}>
            {(data) => (
              <Loaded result={incident}>
                {(detail) => <Evidence items={data.items} evidence={detail.evidence_ids} />}
              </Loaded>
            )}
          </Loaded>
        )}
        {view === "fristen" && <Deadlines items={process.deadlines} />}
        {view === "bearbeitung" && incident && (
          <Loaded result={incident}>{(detail) => <History detail={detail} />}</Loaded>
        )}
        {view === "stoerungen" && <Incidents items={process.incidents} />}
      </div>
    </section>
  );
}

function Deadlines({ items }: { items: Schemas["DeadlineItem"][] }) {
  if (items.length === 0) return <Empty title="Keine Fristen">Für diesen Vorgang lief keine Wartezeit.</Empty>;
  return (
    <ul className="divide-y divide-line">
      {items.map((item) => (
        <li key={item.id} className="px-4 py-3">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <span className="font-medium">Antwort auf „{item.step_label}“</span>
            <Status kind="deadline" code={item.state} />
          </div>
          <Facts
            items={[
              ["Beginn", formatFull(item.started_at)],
              ["Warnung ab", formatFull(item.warn_at)],
              ["Frist endet", formatFull(item.breach_at)],
              [
                "Verletzt seit",
                item.breached_at
                  ? formatFull(item.breached_at)
                  : item.state === "OBSERVATION_GAP"
                    ? UNKNOWN
                    : "Nicht verletzt",
              ],
              ["Antwort", item.resolved_at ? formatFull(item.resolved_at) : openAnswer(item.state)],
              ["Regel", `Interne Regel, Version ${item.policy_version}`],
            ]}
          />
        </li>
      ))}
    </ul>
  );
}

function History({ detail }: { detail: Incident }) {
  return (
    <ol data-testid="history" className="divide-y divide-line">
      {detail.events.map((event, index) => (
        <li key={index} className="grid gap-x-4 px-4 py-3 md:grid-cols-[9rem_1fr]">
          <time dateTime={event.at} title={formatFull(event.at)} className="tabular-nums">
            {formatDateTime(event.at)}
          </time>
          <div>
            <p>
              <span className="font-medium">{incidentEvents[event.kind] ?? event.kind}</span>
              {event.kind === "STATUS_CHANGED" &&
                `: ${lookup(incidentStatus, event.from_status).text} zu ${lookup(incidentStatus, event.to_status).text}`}
              <span className="text-muted"> durch {event.actor}</span>
            </p>
            {event.comment && <p>{event.comment}</p>}
            {event.evidence_event_id && (
              <p className="font-mono text-xs text-muted">{event.evidence_event_id}</p>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

function Incidents({ items }: { items: Schemas["IncidentItem"][] }) {
  if (items.length === 0) return <Empty title="Keine Störungen" />;
  return (
    <ul data-testid="incidents" className="divide-y divide-line">
      {items.map((item) => (
        <li key={item.id} className="flex flex-wrap items-center gap-2 px-4 py-3">
          <TextLink href={`/stoerungen/${item.incident_key}`}>{item.incident_key}</TextLink>
          <Status kind="incident" code={item.status} />
          <span>{item.title}</span>
          <span className="text-muted">seit {formatDateTime(item.opened_at)}</span>
        </li>
      ))}
    </ul>
  );
}

function SourceCase({ detail }: { detail: Incident }) {
  const { incident } = detail;
  return (
    <>
      <PageHeader
        title={incident.incident_key}
        intro={`Betrifft die Quelle ${incident.source}. Erkannt ${formatFull(incident.opened_at)}.`}
      >
        <Status kind="incident" code={incident.status} />
      </PageHeader>
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-4">
          <Finding detail={detail} />
          {detail.quarantine.length > 0 && <QuarantineList items={detail.quarantine} />}
          <Card title={`Betroffene Vorgänge (${detail.affected.length})`}>
            {detail.affected.length === 0 ? (
              <p className="text-muted">Zurzeit ist kein offener Vorgang betroffen.</p>
            ) : (
              <>
                <p className="mb-2 text-muted">
                  Ihr Zustand ist unbekannt, solange die Quelle nicht gelesen werden kann.
                </p>
                <ul className="flex flex-wrap gap-x-4 gap-y-1">
                  {detail.affected.map((item) => (
                    <li key={item.key}>
                      <TextLink href={`/prozesse/${item.key}`}>{item.key}</TextLink>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Card>
          <Card title="Bearbeitung" flush>
            <History detail={detail} />
          </Card>
        </div>
        <div className="min-w-0 space-y-4">
          <IncidentActions detail={detail} />
          {detail.can_explain && (
            <Card title="Erklärung">
              <Explanation incident={incident.incident_key} questions={detail.questions} />
            </Card>
          )}
        </div>
      </div>
    </>
  );
}

export function QuarantineList({ items }: { items: Schemas["QuarantineOut"][] }) {
  return (
    <Card title="Abweichende Fassungen in Quarantäne" data-testid="quarantine">
      <ul className="space-y-3">
        {items.map((item) => (
          <li key={item.id}>
            <p className="mb-1">
              <span className="font-mono text-xs">{item.event_id}</span> aus {item.source},{" "}
              {formatDateTime(item.received_at)}. Gültig bleibt die erste Fassung.
            </p>
            <ul className="list-disc pl-4 text-muted">
              {item.differences.map((difference) => (
                <li key={difference.field}>
                  {fieldNames[difference.field] ?? difference.field}: zuerst{" "}
                  {fieldValue(difference.field, difference.first)}, danach{" "}
                  {fieldValue(difference.field, difference.second)}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </Card>
  );
}
